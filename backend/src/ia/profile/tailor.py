"""Optional tailored copy of a resume variant for one job (SPEC §4.5, decision 031).

  export  JD + the variant's bullets + CONFIRMED claims -> a `resume_tailor` batch
  check   the truth rules for the batch output (run at import, and again before approval)
  build   a separate .tex, draft PDF and report in data/candidate/tailored/<opportunity>/
  approve the owner approves one exact PDF, by SHA-256; any other PDF is not approved

The owner's .tex files are only read. Builds and approvals are rows in the append-only audit log, so
no file next to the PDF can vouch for it: a resume is approved while its PDF is the last one built,
has the approved hash and still passes every check.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.ai import claude_batch
from ia.core.ai.schemas import (
    ResumeTailorInput,
    ResumeTailorOutput,
    TailorBullet,
    TailorClaim,
    TailorProject,
)
from ia.core.config import Config
from ia.core.hashing import normalize_text, sha256_hex
from ia.core.models import (
    AuditLog,
    Batch,
    BatchItem,
    BulletClaim,
    Claim,
    ClaimSkill,
    MatchAssessment,
    Opportunity,
)
from ia.profile import claims as claims_mod
from ia.profile import pdf_checks, resume_tex, variants, wording
from ia.profile import projects as projects_mod
from ia.profile.validator import metric_pattern, numbers, skill_mentioned, ws

TASK = "resume_tailor"


class TailorError(Exception):
    pass


# Anything wrong with the files or settings this depends on: report it, and approve nothing.
ERRORS = (TailorError, variants.VariantError, projects_mod.ProjectsError, yaml.YAMLError,
          ValueError, OSError)  # fmt: skip


# --------------------------------------------------------------------------- LaTeX blocks


@dataclass
class Block:
    """One heading with bullets: lines[start:first] heading, bullets, lines[end] = list end."""

    project_id: str
    section: str
    heading: str
    start: int  # 0-based index of the heading line
    end: int  # index of \resumeItemListEnd
    bullets: list[resume_tex.Item]


def find_blocks(tex: str, aliases: dict[str, list[str]]) -> list[Block]:
    lines = tex.split("\n")
    items = resume_tex.parse(tex, aliases)
    starts = [i for i, ln in enumerate(lines)
              if re.match(r"\\resume(Subheading|ProjectHeading)\b", ln.strip())]  # fmt: skip
    blocks: list[Block] = []
    for n, start in enumerate(starts):
        stop = starts[n + 1] if n + 1 < len(starts) else len(lines)
        inside = [it for it in items if start < it.line <= stop]
        bullets = [it for it in inside if it.kind == "bullet"]
        if not bullets:
            continue  # education entries
        head = next(it for it in inside if it.kind != "bullet")
        if head.project_id is None:
            raise TailorError(f"line {head.line}: {head.text[:60]!r} matches no project alias")
        ends = [i for i in range(start, stop) if lines[i].strip() == r"\resumeItemListEnd"]
        for b in bullets:
            s = b.raw.strip()
            if s.count("{") != s.count("}"):
                raise TailorError(f"line {b.line}: a bullet must be on one line")
        if len(ends) != 1 or bullets[-1].line - 1 > ends[0]:
            raise TailorError(f"line {head.line}: expected one bullet list under the heading")
        blocks.append(Block(head.project_id, head.section, head.text, start, ends[0], bullets))
    ids = [b.project_id for b in blocks]
    if not blocks or len(ids) != len(set(ids)):
        raise TailorError("the resume needs project headings with bullets, each project once")
    return blocks


def _aliases(cfg: Config) -> dict[str, list[str]]:
    return {p.id: p.aliases or [p.name] for p in projects_mod.load(cfg)}


def _base_tex(cfg: Config, variant_id: str) -> str:
    path = cfg.resumes_dir / variants.get_variant(cfg, variant_id).file
    return normalize_text(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------------- input


def build_input(
    session: Session, cfg: Config, opp_id: int, variant_id: str | None = None
) -> ResumeTailorInput:
    opp = session.get(Opportunity, opp_id)
    if opp is None:
        raise TailorError(f"no opportunity {opp_id}")
    jd = Path(opp.jd_path)
    if not jd.exists():
        raise TailorError(f"the job's description is missing ({jd})")
    if variant_id is None:
        m = session.get(MatchAssessment, opp_id)
        variant_id = m.variant_id if m else None
    if variant_id is None:
        raise TailorError("no recommended resume for this job; pass --variant")
    tex = _base_tex(cfg, variant_id)
    blocks = find_blocks(tex, _aliases(cfg))
    entries = {p.id: p for p in projects_mod.load(cfg)}
    shown = {b.project_id for b in blocks}

    caveat_for, caveats = claims_mod.caveat_links(session)
    rows = {c.id: c for c in session.scalars(select(Claim).where(Claim.status == "CONFIRMED"))}
    usable = {
        c.id: c
        for c in sorted(rows.values(), key=lambda c: c.id)
        if c.id not in caveat_for
        and c.qualifier != "historical"
        and (c.project_id is None or c.project_id in shown)
    }
    skills: dict[str, list[str]] = {}
    for cs in session.scalars(select(ClaimSkill).order_by(ClaimSkill.skill)):
        skills.setdefault(cs.claim_id, []).append(cs.skill)

    def mapped(item: resume_tex.Item) -> list[str]:
        q = select(BulletClaim.claim_id).where(BulletClaim.text_hash == item.text_hash)
        ids = [c for c in sorted(session.scalars(q)) if c in usable]
        if not ids:
            raise TailorError(f"line {item.line}: no confirmed claim for {item.text[:60]!r} "
                              "(`ia profile coverage`)")  # fmt: skip
        return ids

    projects = []
    for b in blocks:
        bl = [TailorBullet(line=i.line, text=i.text, claim_ids=mapped(i)) for i in b.bullets]
        p = entries[b.project_id]
        projects.append(TailorProject(id=p.id, heading=b.heading, section=b.section,
                                      status=p.status, blocked_metrics=p.blocked_metrics,
                                      bullets=bl))  # fmt: skip
    fixed = {
        c
        for i in resume_tex.coverable(resume_tex.parse(tex, _aliases(cfg)))
        if i.kind != "bullet"
        for c in mapped(i)
    }
    from ia.outreach.validate import load_list

    return ResumeTailorInput(
        opportunity_id=opp_id,
        company=opp.company_name,
        title=opp.title,
        jd_text=normalize_text(jd.read_text(encoding="utf-8")),
        variant_id=variant_id,
        tex_hash=variants.tex_hash(tex),
        projects=projects,
        fixed_claim_ids=sorted(fixed),
        claims=[
            TailorClaim(
                id=c.id,
                project_id=c.project_id,
                kind=c.kind,
                text=c.text,
                skills=skills.get(c.id, []),
                caveats=[rows[k].text for k in caveats.get(c.id, []) if k in rows],
            )
            for c in usable.values()
        ],
        skills_taxonomy=claims_mod.load_taxonomy(cfg),
        comparison_terms=load_list(cfg.config_dir / "comparison_terms.txt"),
    )


def export(session: Session, cfg: Config, opp_id: int, variant_id: str | None = None) -> Batch:
    return claude_batch.export_batch(
        session, cfg, TASK, [build_input(session, cfg, opp_id, variant_id)]
    )


# ---------------------------------------------------------------------------- truth rules


def plain(text: str) -> str:
    return text.replace("**", "")


def _skills_in(text: str, taxonomy: dict[str, list[str]]) -> set[str]:
    return {k for k, al in taxonomy.items() if skill_mentioned(k, al, text)}


def check(inp: ResumeTailorInput, out: ResumeTailorOutput) -> list[str]:
    """Errors in a batch output, checked against the trusted input. Empty = valid."""
    errs: list[str] = []
    claims = {c.id: c for c in inp.claims}
    jd = ws(inp.jd_text)
    for i, r in enumerate(out.requirements):
        at = f"requirements[{i}]"
        if ws(r.quote) not in jd:
            errs.append(f"{at}: quote not found verbatim in the JD: {r.quote[:80]!r}")
        if unknown := sorted(set(r.claim_ids) - set(claims)):
            errs.append(f"{at}: not confirmed claims of this task: {unknown}")
        if bool(r.claim_ids) == (r.coverage == "none"):
            errs.append(f"{at}: claim_ids must be empty exactly when coverage is 'none'")
        if r.coverage != "full" and not (r.gap or "").strip():
            errs.append(f"{at}: say in `gap` what is not shown")

    want = {p.id: p for p in inp.projects}
    got = [p.id for p in out.projects]
    if sorted(got) != sorted(want):
        return [*errs, f"projects must be exactly {sorted(want)}, each once; got {got}"]
    for p in out.projects:
        src = want[p.id]
        old = {b.line: b for b in src.bullets}
        lines = [b.source_line for b in p.bullets]
        if len(lines) != len(set(lines)) or not set(lines) <= set(old):
            errs.append(f"{p.id}: source_line must be one of {sorted(old)}, each at most once")
            continue
        for b in p.bullets:
            at = f"{p.id} line {b.source_line}"
            if b.text is None:
                if b.claim_ids:
                    errs.append(f"{at}: an unchanged bullet keeps its own claims; use []")
                continue
            errs += [f"{at}: {e}" for e in _check_wording(inp, src, b, old[b.source_line], claims)]
    return errs


def _check_wording(inp, src, b, old, claims) -> list[str]:  # noqa: ANN001
    errs: list[str] = []
    text = plain(b.text)
    if not text.strip() or "\n" in text or b.text.count("**") % 2:
        return ["text must be one non-empty line with paired ** marks"]
    if bad := sorted({ch for ch in text if not (" " <= ch <= "~" or ch in "–—’“”")}):
        errs.append(f"unsupported characters {bad}")
    if not (b.reason or "").strip():
        errs.append("say in `reason` why it was reworded")
    if not b.claim_ids:
        return [*errs, "a reworded bullet must cite confirmed claims"]
    cited = [claims[c] for c in b.claim_ids if c in claims]
    if len(cited) != len(b.claim_ids):
        errs.append(f"not confirmed claims of this task: {sorted(set(b.claim_ids) - set(claims))}")
    if any(c.project_id != src.id for c in cited):
        errs.append("cites a claim of another project")
    if extra := numbers(text) - set().union(*(numbers(c.text) for c in cited)):
        errs.append(f"numbers not in a cited claim: {sorted(extra)}")
    backed = set().union(*(_skills_in(c.text, inp.skills_taxonomy) | set(c.skills) for c in cited))
    if extra := _skills_in(text, inp.skills_taxonomy) - backed:
        errs.append(f"skills not in a cited claim: {sorted(extra)}")
    for m in src.blocked_metrics:
        if metric_pattern(m).search(text):
            errs.append(f"{m!r} is a blocked metric and may never be used")
    errs += wording.check(text, src.status, "project")
    if any(c.caveats for c in cited):
        from ia.outreach.validate import term_pattern

        source = " ".join([old.text, *(c.text for c in cited)])
        for t in inp.comparison_terms:
            if term_pattern(t).search(text) and not term_pattern(t).search(source):
                errs.append(f"{t!r}: a result with a caveat may not be compared")
    return errs


# ------------------------------------------------------------------------- wording review

_STOP = set(
    "a an and any are as at be by can each every for from has have in into is it its more not of "
    "on only or over per so than that the their then these this to up using via was were when "
    "where which while with within without".split()
)
# Words that claim size, impact, ownership or certainty: true only if a claim says so.
_STRONG = set(
    "accurate best complex customer deploy double drive efficient enterprise ensure first "
    "fully guarantee high-performance hundred improve increase large large-scale launch lead "
    "led leverage maintain manage million novel optimize own production production-ready "
    "real-time reduce reliable robust scalable scale seamless secure ship significant "
    "significantly solve spearhead state-of-the-art successfully team thousand train triple "
    "twice user".split()
)


def _stem(w: str) -> str:
    for end in ("ing", "ed", "es", "s", "e"):
        if w.endswith(end) and len(w) - len(end) >= 3:
            w = w[: -len(end)]
            break
    return w[:-1] if len(w) > 3 and w[-1] == w[-2] else w  # shipped -> ship


def _tokens(text: str) -> list[str]:
    return [w.strip("-'./") for w in re.findall(r"[a-z][a-z'+#./-]*", text.lower())]


def review_words(new: str, old: str, claims: list[str], jd: str) -> tuple[list[str], list[str]]:
    """Words the old bullet and the cited claims do not have, as (check, rephrasing).
    `check`: strong words and words that only the JD has. A hint for the owner, not a verdict."""
    known = {_stem(t) for s in [old, *claims] for w in _tokens(s) for t in [w, *w.split("-")]}
    strong, in_jd = {_stem(w) for w in _STRONG}, {_stem(w) for w in _tokens(jd)}
    flagged, other = [], []
    for w in dict.fromkeys(_tokens(plain(new))):
        st = _stem(w)
        if not w or w in _STOP or st in known or all(_stem(p) in known for p in w.split("-")):
            continue
        if st in strong:
            flagged.append(f"{w} (strong claim)")
        elif st in in_jd:
            flagged.append(f"{w} (from the job description)")
        else:
            other.append(w)
    return flagged, other


# --------------------------------------------------------------------------------- render

_ESC = {"\\": r"\textbackslash{}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
        "–": "--", "—": "---", "’": "'", "“": "``", "”": "''",
        **{c: "\\" + c for c in "&%$#_{}"}}  # fmt: skip

# Dates sit next to their heading instead of at the right margin, and icons become words: both
# extractors then read the page in order (decision 031).
LAYOUT = r"""
% --- tailored copy: single-column headings and no icons
\def\tailorsep#1{\if\relax\detokenize{#1}\relax\else{} | \fi}
\def\resumeSubheading#1#2#3#4{\vspace{-2pt}\item {\def\hfill{| }%
  \textbf{#1}\tailorsep{#2}\textbf{\small #2} \\
  \textit{\small #3}\tailorsep{#4}\textit{\small #4}}\vspace{-5pt}}
\def\resumeProjectHeading#1#2{\item {\small #1\tailorsep{#2}\textbf{\small #2}}\vspace{-5pt}}
\def\faEnvelope{Email}\def\faLinkedin{LinkedIn}\def\faGithub{GitHub}
"""


def to_latex(text: str) -> str:
    parts = text.split("**")  # odd parts are bold; check() made sure the marks are paired
    esc = ["".join(_ESC.get(c, c) for c in p) for p in parts]
    return "".join(rf"\textbf{{{p}}}" if n % 2 else p for n, p in enumerate(esc))


def render(tex: str, blocks: list[Block], out: ResumeTailorOutput) -> str:
    """The base resume with its bullets chosen, ordered and reworded; projects move only within
    their section. Every other line is copied as it is."""
    lines = tex.split("\n")
    by_id = {b.project_id: b for b in blocks}
    new: dict[str, list[str]] = {}
    for p in out.projects:
        b = by_id[p.id]
        raw = {i.line: i.raw for i in b.bullets}
        body = lines[b.start : b.bullets[0].line - 1]
        for x in p.bullets:
            body.append(raw[x.source_line] if x.text is None
                        else rf"        \resumeItem{{{to_latex(x.text)}}}")  # fmt: skip
        new[p.id] = [*body, lines[b.end]]
    result, at = [], 0
    queue = {
        s: [p.id for p in out.projects if by_id[p.id].section == s]
        for s in {b.section for b in blocks}
    }
    for b in blocks:  # slots keep their place; the nth chosen project fills the nth slot
        result += lines[at : b.start] + new[queue[b.section].pop(0)]
        at = b.end + 1
    text = "\n".join(result + lines[at:])
    return text.replace("\\begin{document}", LAYOUT + "\n\\begin{document}", 1)


# ---------------------------------------------------------------------------------- build


def folder(cfg: Config, opp_id: int) -> Path:
    return cfg.candidate_dir / "tailored" / str(opp_id)


@dataclass
class Task:
    item_id: int
    inp: ResumeTailorInput
    out: ResumeTailorOutput
    refs: dict[str, str]  # claim id -> source


def load_task(session: Session, cfg: Config, opp_id: int) -> Task:
    """The newest result for this job, re-checked against today's resume, JD and claims. If it
    failed or is out of date this raises: an older result is never used instead."""
    q = (select(BatchItem).join(Batch, Batch.id == BatchItem.batch_id)
         .where(Batch.task_type == TASK, Batch.status != "CANCELLED")
         .order_by(BatchItem.id.desc()))  # fmt: skip
    item = next((i for i in session.scalars(q)
                 if json.loads(i.input_json)["opportunity_id"] == opp_id), None)  # fmt: skip
    if item is None:
        raise TailorError(f"nothing for job {opp_id} yet: `ia resume tailor {opp_id}`")
    if item.status != "VALID" or item.output_json is None:
        raise TailorError(f"batch {item.batch_id} is {item.status} for job {opp_id}: "
                          "process or fix it first")  # fmt: skip
    old = ResumeTailorInput.model_validate_json(item.input_json)
    out = ResumeTailorOutput.model_validate_json(item.output_json)
    new = build_input(session, cfg, opp_id, old.variant_id)
    stale = [n for n, a, b in (
        ("job description", old.jd_text, new.jd_text),
        ("base resume", old.tex_hash, new.tex_hash),
        ("bullets, their claims or a project's status", old.projects, new.projects),
    ) if a != b]  # fmt: skip
    was, now = ({c.id: c for c in x.claims} for x in (old, new))
    cited = {c for r in out.requirements for c in r.claim_ids} | _shown_claims(old, out)
    if changed := sorted(c for c in cited if was.get(c) != now.get(c)):
        stale.append(f"claims {changed}")
    errs = [f"changed since the batch: {s}" for s in stale] + check(new, out)
    if errs:
        raise TailorError("not usable, run `ia resume tailor` again:\n  " + "\n  ".join(errs))
    refs = {c.id: c.source_ref for c in session.scalars(select(Claim)) if c.id in now}
    return Task(item.id, new, out, refs)


def _shown_claims(inp: ResumeTailorInput, out: ResumeTailorOutput) -> set[str]:
    mapped = {b.line: b.claim_ids for p in inp.projects for b in p.bullets}
    shown = set(inp.fixed_claim_ids)
    for p in out.projects:
        for b in p.bullets:
            shown.update(mapped[b.source_line] if b.text is None else b.claim_ids)
    return shown


def _render_task(cfg: Config, t: Task) -> str:
    tex = _base_tex(cfg, t.inp.variant_id)
    return render(tex, find_blocks(tex, _aliases(cfg)), t.out)


@dataclass
class Built:
    pdf: Path
    pdf_sha256: str
    failures: list[str]
    notes: list[str]
    report: Path


def build(cfg: Config, opp_id: int) -> Built:
    from ia.core.db import session_scope

    with session_scope(cfg) as s:  # closed before the compile, which is slow
        t = load_task(s, cfg, opp_id)
    d = folder(cfg, opp_id)
    d.mkdir(parents=True, exist_ok=True)
    try:
        for name in ("draft.pdf", "draft.tex", "report.md"):
            (d / name).unlink(missing_ok=True)  # only this tool's own output
        for old in d.glob("resume-*.pdf"):  # an approved copy no longer matches a new draft
            old.replace(d / f"superseded-{old.name}")
    except OSError as e:
        raise TailorError(f"cannot replace the old draft (is the PDF open?): {e}") from e
    tex = _render_task(cfg, t)
    (d / "draft.tex").write_text(tex, encoding="utf-8", newline="\n")
    pdf, log = variants.run_tectonic(d / "draft.tex", d)
    if pdf is None:
        raise TailorError("compile failed:\n" + "\n".join(log.strip().splitlines()[-15:]))
    fails, notes = pdf_checks.check(pdf, tex)
    sha = sha256_hex(pdf.read_bytes())
    report = d / "report.md"
    report.write_text(report_md(t, sha, fails, notes), encoding="utf-8", newline="\n")
    with session_scope(cfg) as s:
        _record(s, "system", BUILT, opp_id, sha, {"batch_item": t.item_id, "failures": fails})
    return Built(pdf, sha, fails, notes, report)


# ------------------------------------------------------------------------------- approval


BUILT, APPROVED = "tailored_resume_build", "tailored_resume_approve"


def _record(session: Session, actor: str, action: str, opp_id: int, sha: str,
            details: dict | None = None) -> None:
    audit.record(session, actor=actor, action=action, entity_type="tailored_resume",
                 entity_id=str(opp_id), after=sha, details=details)  # fmt: skip


def _last(session: Session, action: str, opp_id: int) -> AuditLog | None:
    return session.scalar(
        select(AuditLog)
        .where(AuditLog.action == action, AuditLog.entity_id == str(opp_id))
        .order_by(AuditLog.id.desc()).limit(1))  # fmt: skip


def problems(session: Session, cfg: Config, opp_id: int) -> tuple[str | None, list[str]]:
    """(hash of the draft PDF, why it may not be approved). Every check runs again here."""
    d = folder(cfg, opp_id)
    built = _last(session, BUILT, opp_id)
    if not (d / "draft.pdf").exists() or built is None:
        return None, [f"no finished draft: `ia resume build {opp_id}`"]
    sha = sha256_hex((d / "draft.pdf").read_bytes())
    try:
        t = load_task(session, cfg, opp_id)
        tex = _render_task(cfg, t)
    except ERRORS as e:
        return sha, [str(e)]
    errs = []
    if json.loads(built.details_json)["batch_item"] != t.item_id:
        errs.append("a newer batch result exists: build again")
    if built.after != sha:
        errs.append("draft.pdf changed after it was built: build again")
    if not (d / "draft.tex").exists() or (d / "draft.tex").read_text(encoding="utf-8") != tex:
        errs.append("draft.tex is not what the checked result produces: build again")
    if not errs:  # the PDF is the one that was built, so read it with the checks of today
        errs += pdf_checks.check(d / "draft.pdf", tex)[0]
    return sha, errs


def approve(session: Session, cfg: Config, opp_id: int, pdf_sha256: str) -> Path:
    """Owner only. Approves exactly the PDF with this hash and writes the copy to use."""
    sha, errs = problems(session, cfg, opp_id)
    if errs:
        raise TailorError("cannot approve:\n  " + "\n  ".join(errs))
    d = folder(cfg, opp_id)
    data = (d / "draft.pdf").read_bytes()
    if sha != pdf_sha256 or sha256_hex(data) != pdf_sha256:
        raise TailorError("the PDF is not the one you reviewed: review it again")
    final = d / f"resume-{pdf_sha256[:8]}.pdf"
    final.write_bytes(data)
    _record(session, "owner", APPROVED, opp_id, pdf_sha256)
    return final


def status(session: Session, cfg: Config, opp_id: int) -> tuple[str, list[str]]:
    """APPROVED only while the approved hash is the current PDF, its copy, and it still passes."""
    sha, errs = problems(session, cfg, opp_id)
    row = _last(session, APPROVED, opp_id)
    if row is None:
        return ("BLOCKED" if errs else "DRAFT"), errs
    approved = row.after
    if sha != approved:
        errs.insert(0, f"approval was for PDF {approved[:8]}, not the current draft")
    copy = folder(cfg, opp_id) / f"resume-{approved[:8]}.pdf"
    if not copy.exists() or sha256_hex(copy.read_bytes()) != approved:
        errs.append(f"{copy.name} is missing or changed")
    return ("APPROVAL INVALID" if errs else "APPROVED"), errs


# --------------------------------------------------------------------------------- report


def _cell(s: str) -> str:
    return ws(s).replace("|", "\\|")


def _word_diff(old: str, new: str) -> str:
    import difflib

    a, b = old.split(), new.split()
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(" ".join(a[i1:i2]))
            continue
        if i2 > i1:
            out.append("~~" + " ".join(a[i1:i2]) + "~~")
        if j2 > j1:
            out.append("**" + " ".join(b[j1:j2]) + "**")
    return " ".join(out)


def report_md(t: Task, sha: str, fails: list[str], notes: list[str]) -> str:
    inp, out = t.inp, t.out
    claims = {c.id: c for c in inp.claims}
    shown = _shown_claims(inp, out)
    L = [
        f"# Tailored resume: {inp.company}, {inp.title}",
        "",
        f"- Job {inp.opportunity_id}, based on variant `{inp.variant_id}`",
        f"- `draft.pdf` SHA-256: `{sha}`",
        f"- At build time: {'**BLOCKED**, see PDF checks' if fails else 'DRAFT, not approved'}. "
        f"Current state: `ia resume status {inp.opportunity_id}`",
        "",
        "## PDF checks",
        "",
        *([f"- FAIL: {f}" for f in fails] or ["- All passed: one page, text and dates in order, "
                                             "links, readable fonts, no hidden text"]),
        *[f"- Note: {n}" for n in notes],
        "",
        "## Requirements",
        "",
        "Counts of what the job states, judged by the batch from confirmed claims. Not a score.",
        "",
        "| Type | Stated | Full | Partial | None |",
        "|---|---|---|---|---|",
    ]  # fmt: skip
    for kind in ("required", "preferred", "experience", "education", "responsibility"):
        rs = [r.coverage for r in out.requirements if r.kind == kind]
        L.append(f"| {kind} | {len(rs)} | " + " | ".join(
            str(rs.count(c)) for c in ("full", "partial", "none")) + " |")  # fmt: skip
    L += ["", "| Job says | Type | Coverage | Evidence | On this resume | Not shown |",
          "|---|---|---|---|---|---|"]  # fmt: skip
    doubtful = []
    for r in out.requirements:
        on = "–" if not r.claim_ids else "yes" if set(r.claim_ids) <= shown else (
            "partly" if set(r.claim_ids) & shown else "**no, though confirmed**")  # fmt: skip
        ev = ", ".join(r.claim_ids) or "no evidence"
        L.append(f"| {_cell(r.quote)} | {r.kind} | {r.coverage} | {ev} | {on} | "
                 f"{_cell(r.gap or '')} |")  # fmt: skip
        have = {s for c in r.claim_ids
                for s in {*claims[c].skills, *_skills_in(claims[c].text, inp.skills_taxonomy)}}
        lack = _skills_in(r.quote, inp.skills_taxonomy) - have
        if r.coverage == "full" and lack:
            doubtful.append(f"{_cell(r.quote)[:80]!r} is marked full, but the claims do not name: "
                            f"{', '.join(sorted(lack))}")  # fmt: skip
    quoted = " ".join(r.quote for r in out.requirements)
    left = _skills_in(inp.jd_text, inp.skills_taxonomy) - _skills_in(quoted, inp.skills_taxonomy)
    if left:
        doubtful.append("the job names these, but no requirement above does: "
                        + ", ".join(sorted(left)))  # fmt: skip
    if doubtful:
        L += ["", "Check these:", "", *[f"- {d}" for d in doubtful]]

    L += ["", "## Changes", ""]
    for p in out.projects:
        src = next(x for x in inp.projects if x.id == p.id)
        same = [x.id for x in inp.projects if x.section == src.section]
        now = [x.id for x in out.projects if x.id in same]
        moved = same.index(p.id) != now.index(p.id)
        L += [f"### {src.heading}", "",
              f"{src.section}, position {now.index(p.id) + 1} of {len(now)}"
              + (f" (was {same.index(p.id) + 1})" if moved else ""), ""]  # fmt: skip
        old = {b.line: b for b in src.bullets}
        order = [b.line for b in src.bullets]
        for n, b in enumerate(p.bullets, 1):
            o = old[b.source_line]
            was = order.index(b.source_line) + 1
            ids = o.claim_ids if b.text is None else b.claim_ids
            where = f"was {was}" if was != n else "same place"
            if b.text is None:
                L.append(f"{n}. **Unchanged wording** ({where}): {o.text}")
                L.append(f"   - Evidence: {', '.join(ids)}")
                texts = [claims[c].text for c in ids]
                weak, _ = review_words(o.text, "", texts, inp.jd_text)
                weak += [f"{n} (number not in its claims)"
                         for n in sorted(numbers(o.text) - set().union(*map(numbers, texts)))]
                if weak:
                    L.append(f"   - **Check your own wording:** {', '.join(weak)}")
            else:
                new = plain(b.text)
                L += [f"{n}. **Reworded** ({where}). Reason: {ws(b.reason or '')}",
                      f"   - Before: {o.text}", f"   - After: {new}",
                      f"   - Diff: {_word_diff(o.text, new)}"]  # fmt: skip
                L += [f"   - Evidence {c}: {claims[c].text} (`{t.refs[c]}`)" for c in ids]
                flagged, other = review_words(
                    new, o.text, [claims[c].text for c in ids], inp.jd_text)  # fmt: skip
                if flagged:
                    L.append(f"   - **Check, may be unsupported:** {', '.join(flagged)}")
                if other:
                    L.append(f"   - New words, probably only phrasing: {', '.join(other)}")
                if gone := sorted(numbers(o.text) - numbers(new)):
                    L.append(f"   - Numbers no longer shown: {', '.join(gone)}")
            for cav in dict.fromkeys(x for c in ids for x in claims[c].caveats):
                L.append(f"   - Caveat to be ready for: {cav}")
        kept = {b.source_line for b in p.bullets}
        L += [f"- **Left out**: {b.text} ({', '.join(b.claim_ids)})"
              for b in src.bullets if b.line not in kept]  # fmt: skip
        L.append("")

    gaps = [r for r in out.requirements if r.coverage == "none"]
    hidden = [r for r in out.requirements if r.claim_ids and not set(r.claim_ids) & shown]
    L += ["## Recommended next steps", ""]
    L += [f"- Confirmed but not shown: {_cell(r.quote)} ({', '.join(r.claim_ids)})" for r in hidden]
    L += [f"- No evidence: {_cell(r.quote)}. Add a claim only if you have really done it."
          for r in gaps]  # fmt: skip
    L += [
        "- Read every reworded bullet. The checks cover numbers, known skill names, claims and "
        "project status; they cannot prove that other wording is true.",
        "- Open `draft.pdf` and look at it. The extractors used here are not a real ATS.",
        "",
    ]
    return "\n".join(L)
