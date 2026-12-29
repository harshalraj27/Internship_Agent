"""The claim ledger.

- Extraction inputs are built here from projects.yaml, the synced repo cache and the primary
  resume variant. Each claim-extraction task covers ONE project (or the profile part of the
  resume: education, achievements, skills).
- A valid batch row creates PROPOSED claims (actor claude_batch). The only other way is an
  owner statement (`attest`: availability), stored verbatim as its own evidence file, also
  PROPOSED until the owner confirms it.
- Only owner actions confirm, reject or edit (actor owner, audited).
- A changed/removed project marks its claims STALE and flags the variants using them.
- Coverage: every claim-bearing resume line needs >= 1 CONFIRMED claim, and every number on
  the line must appear in one of those confirmed claims.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ia.core import audit, states
from ia.core.ai.schemas import (
    ClaimExtractInput,
    ClaimExtractOutput,
    ProjectContext,
    ResumeLine,
    SourceDoc,
)
from ia.core.config import Config
from ia.core.hashing import normalize_text, sha256_hex
from ia.core.models import (
    BulletClaim,
    Claim,
    ClaimCaveat,
    ClaimSkill,
    EvidenceSource,
    ResumeVariant,
    VariantBullet,
    utcnow,
)
from ia.profile import projects as projects_mod
from ia.profile import resume_tex, validator, wording

SELF_ATTESTED_KINDS = ("education", "achievement")
# owner statements: not on the resume or in a repo
ATTEST_KINDS = ("availability", "project", "achievement")
DOC_CATEGORIES = ("doc", "results", "config")


class LedgerError(Exception):
    pass


def text_hash(text: str) -> str:
    return sha256_hex(" ".join(text.split()))


def load_taxonomy(cfg: Config) -> dict[str, list[str]]:
    data = yaml.safe_load((cfg.config_dir / "skills.yaml").read_text(encoding="utf-8")) or {}
    return {str(k): [str(a) for a in v] for k, v in data.items()}


def canonical_skill(cfg: Config, name: str) -> str | None:
    low = name.strip().lower()
    for canonical, aliases in load_taxonomy(cfg).items():
        if low == canonical.lower() or low in (a.lower() for a in aliases):
            return canonical
    return None


# ----------------------------------------------------------------------------- sources


def ensure_source(
    session: Session,
    *,
    kind: str,
    ref: str,
    path: Path,
    project_id: str | None,
    sha: str | None = None,
) -> EvidenceSource:
    row = session.scalar(select(EvidenceSource).where(EvidenceSource.ref == ref))
    content_hash = sha256_hex(normalize_text(path.read_text(encoding="utf-8", errors="replace")))
    if row is None:
        row = EvidenceSource(
            kind=kind,
            ref=ref,
            project_id=project_id,
            sha=sha,
            path=str(path),
            content_hash=content_hash,
        )
        session.add(row)
        session.flush()
    elif row.content_hash != content_hash:
        raise LedgerError(f"{ref}: cached content changed but the ref is pinned; re-sync")
    return row


def resume_ref(file: str, tex: str) -> str:
    return f"resume:{file}@{sha256_hex(normalize_text(tex))[:12]}"


def primary_variant(cfg: Config) -> tuple[str, Path]:
    from ia.profile.variants import load_variants

    for v in load_variants(cfg):
        if not v.derived_from:
            return v.file, cfg.resumes_dir / v.file
    raise LedgerError("no primary (non-derived) variant in config/variants.yaml")


def _aliases(cfg: Config) -> dict[str, list[str]]:
    return {p.id: p.aliases or [p.name] for p in projects_mod.load(cfg)}


def build_input(session: Session, cfg: Config, project_id: str | None) -> ClaimExtractInput:
    """Build one claim-extraction task. project_id None -> profile scope."""
    file, path = primary_variant(cfg)
    tex = path.read_text(encoding="utf-8")
    items = resume_tex.coverable(resume_tex.parse(tex, _aliases(cfg)))
    mine = [i for i in items if i.project_id == project_id]
    if not mine:
        raise LedgerError(f"no resume lines for {project_id or 'profile'} in {file}")
    rref = resume_ref(file, tex)
    ensure_source(session, kind="resume", ref=rref, path=path, project_id=None)
    lines = [ResumeLine(line=i.line, section=i.section, kind=i.kind, text=i.text) for i in mine]
    sources = [
        SourceDoc(
            source_id="R",
            kind="resume",
            ref=rref,
            text="\n".join(f"L{ln.line}: {ln.text}" for ln in lines),
            lines=lines,
        )
    ]
    context = None
    if project_id is not None:
        p = projects_mod.get(cfg, project_id)
        context = ProjectContext(
            id=p.id,
            name=p.name,
            status=p.status,
            kind=p.kind,
            aliases=p.aliases,
            historical_metrics=p.historical_metrics,
            blocked_metrics=p.blocked_metrics,
        )
        sources += _repo_sources(session, cfg, p)
        for n, f in enumerate(p.evidence, start=1):
            ep = cfg.evidence_dir / f
            ref = (
                f"evidence:{f}@{sha256_hex(ep.read_text(encoding='utf-8', errors='replace'))[:12]}"
            )
            ensure_source(session, kind="evidence_file", ref=ref, path=ep, project_id=p.id)
            sources.append(
                SourceDoc(
                    source_id=f"E{n}",
                    kind="evidence_file",
                    ref=ref,
                    text=ep.read_text(encoding="utf-8", errors="replace"),
                )
            )
    return ClaimExtractInput(
        scope="project" if project_id else "profile",
        project=context,
        resume_file=file,
        cover_lines=[i.line for i in mine],
        sources=sources,
        skills_taxonomy=load_taxonomy(cfg),
    )


def _repo_sources(session: Session, cfg: Config, p: projects_mod.ProjectEntry) -> list[SourceDoc]:
    from ia.core.models import Project
    from ia.profile import github

    if not p.repo:
        return []
    row = session.get(Project, p.id)
    if row is None or not row.last_sha:
        raise LedgerError(f"{p.id}: repo not synced yet; run `ia project sync {p.id}`")
    folder = cfg.repos_dir / p.repo.replace("/", "__", 1) / row.last_sha
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    out: list[SourceDoc] = []
    n = 0
    entries = [e for e in manifest["selected"] if e["category"] in DOC_CATEGORIES]
    entries += manifest.get("computed", [])
    for e in entries:
        if e.get("error"):
            continue
        local = folder / (e.get("digest") or e["local"])
        path_label = e["path"] + ("#metrics-digest" if e.get("digest") else "")
        kind = "repo_computed" if e.get("category") == "computed" else "repo_file"
        ref = github.source_ref(p.repo, row.last_sha, path_label)
        ensure_source(session, kind=kind, ref=ref, path=local, project_id=p.id, sha=row.last_sha)
        n += 1
        out.append(
            SourceDoc(
                source_id=f"S{n}",
                kind=kind,
                ref=ref,
                text=local.read_text(encoding="utf-8", errors="replace"),
            )
        )
    return out


# ------------------------------------------------------------------------- batch -> ledger


def _next_id(session: Session, project_id: str | None) -> str:
    prefix = f"C-{(project_id or 'profile').upper()}-"
    count = session.scalar(select(func.count()).where(Claim.id.like(prefix + "%"))) or 0
    return f"{prefix}{count + 1:03d}"


def ingest(
    session: Session, batch_id: str, task_id: str, inp: ClaimExtractInput, out: ClaimExtractOutput
) -> list[str]:
    """Create PROPOSED claims from one valid batch row. Returns the new claim ids."""
    project_id = inp.project.id if inp.project else None
    refs = {s.source_id: s for s in inp.sources}
    line_hash = {
        ln.line: text_hash(ln.text) for s in inp.sources if s.kind == "resume" for ln in s.lines
    }
    created: list[str] = []
    for c in out.claims:
        src_doc = refs[c.source_id]
        src = session.scalar(select(EvidenceSource).where(EvidenceSource.ref == src_doc.ref))
        if src is None:
            raise LedgerError(f"evidence source {src_doc.ref} missing from DB")
        qline = validator.quote_line(inp, c)
        source_ref = src_doc.ref + (f":L{qline}" if qline else "")
        dup = session.scalar(
            select(Claim).where(
                Claim.project_id.is_(None)
                if project_id is None
                else Claim.project_id == project_id,
                Claim.text == c.text,
                Claim.source_ref == source_ref,
                Claim.status != "REJECTED",
            )
        )
        if dup is not None:
            continue
        cid = _next_id(session, project_id)
        session.add(
            Claim(
                id=cid,
                project_id=project_id,
                kind=c.kind,
                text=c.text,
                status="PROPOSED",
                qualifier=c.qualifier,
                source_id=src.id,
                source_ref=source_ref,
                source_quote=c.source_quote,
                batch_id=batch_id,
                task_id=task_id,
            )
        )
        session.flush()
        for skill in sorted(set(c.skills)):
            session.add(ClaimSkill(claim_id=cid, skill=skill))
        lines = set(c.resume_lines) | ({qline} if qline and qline in line_hash else set())
        for h in sorted({line_hash[ln] for ln in lines if ln in line_hash}):
            session.add(BulletClaim(text_hash=h, claim_id=cid))
        audit.record(
            session,
            actor="claude_batch",
            action="claim_propose",
            entity_type="claim",
            entity_id=cid,
            after="PROPOSED",
            details={"batch": batch_id, "task": task_id},
        )
        created.append(cid)
    return created


# --------------------------------------------------------------------------- owner actions


def attest(session: Session, cfg: Config, kind: str, text: str, *,
           supersedes: str | None = None, project_id: str | None = None) -> Claim:  # fmt: skip
    """Owner statement -> PROPOSED claim (e.g. availability). The text is stored verbatim as an
    owner_statement evidence file so the claim quotes a pinned source like every other claim.
    Idempotent: the same statement twice returns the existing claim. `supersedes`: the old
    claim of the same kind goes STALE (kept, never deleted) and the new one records it."""
    if kind not in ATTEST_KINDS:
        raise LedgerError(f"kind must be one of {ATTEST_KINDS}")
    if (kind == "project") != (project_id is not None):
        raise LedgerError("a project statement needs a project id, and only it can have one")
    project = session.get(projects_mod.Project, project_id) if project_id else None
    if project_id and (project is None or project.removed_at is not None):
        raise LedgerError(f"unknown project {project_id!r}")
    old = _get(session, supersedes) if supersedes else None
    if old is not None and (old.kind != kind or old.status not in ("PROPOSED", "CONFIRMED")):
        raise LedgerError(f"{old.id} is a {old.status} {old.kind} claim; can't supersede it")
    text = " ".join(text.split())
    if not text:
        raise LedgerError("statement is empty")
    h = sha256_hex(text)[:12]
    path = cfg.candidate_dir / "statements" / f"{kind}-{h}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(text + "\n", encoding="utf-8")
    ref = f"owner:{kind}@{h}"
    src = ensure_source(session, kind="owner_statement", ref=ref, path=path,
                        project_id=project_id)  # fmt: skip
    have = session.scalar(select(Claim).where(Claim.source_ref == ref, Claim.status != "REJECTED"))
    if have is not None:
        return have
    cid = _next_id(session, project_id)
    in_progress = project is not None and project.status == "in_progress"
    c = Claim(id=cid, project_id=project_id, qualifier="in_progress" if in_progress else None,
              kind=kind, text=text, status="PROPOSED", source_id=src.id,
              source_ref=ref, source_quote=text, supersedes=supersedes)  # fmt: skip
    session.add(c)
    session.flush()
    session.add_all(ClaimSkill(claim_id=cid, skill=k) for k, names in load_taxonomy(cfg).items()
                    if validator.skill_mentioned(k, names, text))  # fmt: skip
    audit.record(session, actor="owner", action="claim_attest", entity_type="claim",
                 entity_id=cid, after="PROPOSED",
                 details={"kind": kind, "ref": ref, "supersedes": supersedes})  # fmt: skip
    if old is not None:
        reason = f"superseded by {cid}"
        states.transition(session, "claim", old, old.id, "STALE", actor="owner",
                          details={"reason": reason})  # fmt: skip
        old.stale_reason = reason
    return c


def _get(session: Session, claim_id: str) -> Claim:
    c = session.get(Claim, claim_id)
    if c is None:
        raise LedgerError(f"unknown claim {claim_id}")
    return c


def confirm(session: Session, claim_id: str, *, note: str | None = None) -> Claim:
    c = _get(session, claim_id)
    states.transition(
        session,
        "claim",
        c,
        claim_id,
        "CONFIRMED",
        actor="owner",
        details={"note": note} if note else None,
    )
    c.confirmed_at, c.confirmed_by = utcnow(), "owner"
    if note:
        c.notes = note
    return c


def reject(session: Session, claim_id: str, *, reason: str) -> Claim:
    c = _get(session, claim_id)
    states.transition(
        session, "claim", c, claim_id, "REJECTED", actor="owner", details={"reason": reason}
    )
    c.notes = reason
    return c


def edit(session: Session, cfg: Config, claim_id: str, new_text: str) -> Claim:
    """Owner edit. The truth rules still apply: numbers must be in the stored quote, blocked
    and historical metrics are checked, and wording must fit the project status. A confirmed
    claim goes back to PROPOSED so the owner re-confirms the new wording."""
    c = _get(session, claim_id)
    new_text = " ".join(new_text.split())
    errors: list[str] = []
    missing = validator.numbers(new_text) - validator.numbers(c.source_quote)
    if missing:
        errors.append(f"numbers not in the source quote: {sorted(missing)}")
    if c.project_id:
        p = projects_mod.get(cfg, c.project_id)
        for m in p.blocked_metrics:
            if validator.metric_pattern(m).search(new_text):
                errors.append(f"{m!r} is blocked")
        if c.qualifier != "historical" and any(
            validator.metric_pattern(m).search(new_text) for m in p.historical_metrics
        ):
            errors.append("historical metric in a non-historical claim")
        errors += wording.check(new_text, p.status, c.kind)
    if errors:
        raise LedgerError("; ".join(errors))
    before = c.text
    c.text = new_text
    audit.record(
        session,
        actor="owner",
        action="claim_edit",
        entity_type="claim",
        entity_id=claim_id,
        details={"before": before, "after": new_text},
    )
    if c.status == "CONFIRMED":
        states.transition(
            session,
            "claim",
            c,
            claim_id,
            "PROPOSED",
            actor="owner",
            details={"reason": "edited; re-confirm"},
        )
    return c


def self_attested_group(session: Session) -> list[Claim]:
    q = (
        select(Claim)
        .join(EvidenceSource, EvidenceSource.id == Claim.source_id)
        .where(
            Claim.project_id.is_(None),
            Claim.kind.in_(SELF_ATTESTED_KINDS),
            EvidenceSource.kind == "resume",
            Claim.status == "PROPOSED",
        )
        .order_by(Claim.id)
    )
    return list(session.scalars(q))


def confirm_group(session: Session, group: str) -> list[str]:
    if group != "self-attested":
        raise LedgerError("only --group self-attested is supported")
    ids = []
    for c in self_attested_group(session):
        confirm(session, c.id, note="self-attested (resume); confirmed by owner as a group")
        ids.append(c.id)
    audit.record(
        session,
        actor="owner",
        action="claim_confirm_group",
        entity_type="claim",
        entity_id="group:self-attested",
        details={"claims": ids},
    )
    return ids


def retag(session: Session, cfg: Config, *, apply: bool) -> dict[str, list[str]]:
    """Add skill tags to PROPOSED claims after skills.yaml gains aliases. Deterministic.

    A skill is added only if BOTH the claim's source quote and its text mention it (same
    matcher as the validator), so a quote that merely contains a code fence or a side remark
    doesn't tag the claim. Additive only: never removes a tag, never touches claims the owner
    has confirmed, rejected or that are stale. Returns {claim_id: [added skills]}."""
    taxonomy = load_taxonomy(cfg)
    added: dict[str, list[str]] = {}
    for c in session.scalars(select(Claim).where(Claim.status == "PROPOSED").order_by(Claim.id)):
        have = set(session.scalars(select(ClaimSkill.skill).where(ClaimSkill.claim_id == c.id)))
        new = [
            skill
            for skill, aliases in taxonomy.items()
            if skill not in have
            and validator.skill_mentioned(skill, aliases, c.source_quote)
            and validator.skill_mentioned(skill, aliases, c.text)
        ]
        if not new:
            continue
        added[c.id] = sorted(new)
        if apply:
            for skill in added[c.id]:
                session.add(ClaimSkill(claim_id=c.id, skill=skill))
            audit.record(
                session,
                actor="system",
                action="claim_retag",
                entity_type="claim",
                entity_id=c.id,
                details={"added_skills": added[c.id], "rule": "quote and text mention it"},
            )
    return added


def caveat_links(session: Session) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """({caveat_id: [targets it qualifies]}, {target_id: [caveats attached to it]})."""
    caveat_for: dict[str, list[str]] = {}
    caveats: dict[str, list[str]] = {}
    rows = session.execute(
        select(ClaimCaveat.caveat_id, ClaimCaveat.target_id).order_by(
            ClaimCaveat.caveat_id, ClaimCaveat.target_id
        )
    )
    for cav, tgt in rows:
        caveat_for.setdefault(cav, []).append(tgt)
        caveats.setdefault(tgt, []).append(cav)
    return caveat_for, caveats


def add_caveat(session: Session, caveat_id: str, target_ids: list[str]) -> list[str]:
    """Owner action: mark `caveat_id` as a caveat on each target. Returns the targets newly
    linked (re-marking an existing link is a no-op).

    Rules: the caveat is CONFIRMED; targets exist, are not REJECTED and belong to the same
    project; no self-links and no chains (a caveat is never a target, a target never a caveat).
    """
    cav = _get(session, caveat_id)
    if cav.status != "CONFIRMED":
        raise LedgerError(f"{caveat_id} is {cav.status}; only a CONFIRMED claim can be a caveat")
    if not target_ids:
        raise LedgerError("give at least one target claim")
    caveat_for, caveats = caveat_links(session)
    if caveat_id in caveats:
        raise LedgerError(f"{caveat_id} already has caveats attached; it can't also be one")
    added = []
    for tid in dict.fromkeys(target_ids):
        tgt = _get(session, tid)
        if tid == caveat_id:
            raise LedgerError("a claim can't be a caveat on itself")
        if tgt.status == "REJECTED":
            raise LedgerError(f"{tid} is REJECTED")
        if tgt.project_id != cav.project_id:
            raise LedgerError(f"{tid} is in another project than {caveat_id}")
        if tid in caveat_for:
            raise LedgerError(f"{tid} is itself a caveat; caveats don't chain")
        if tid in caveat_for.get(caveat_id, []):
            continue
        session.add(ClaimCaveat(caveat_id=caveat_id, target_id=tid))
        added.append(tid)
    if added:
        audit.record(
            session,
            actor="owner",
            action="claim_caveat_add",
            entity_type="claim",
            entity_id=caveat_id,
            details={"targets": added},
        )
    session.flush()
    return added


def remove_caveat(session: Session, caveat_id: str, target_ids: list[str]) -> list[str]:
    """Owner action: unlink a caveat from targets. Returns the targets actually unlinked."""
    removed = []
    for tid in dict.fromkeys(target_ids):
        row = session.get(ClaimCaveat, (caveat_id, tid))
        if row is not None:
            session.delete(row)
            removed.append(tid)
    if removed:
        audit.record(
            session,
            actor="owner",
            action="claim_caveat_remove",
            entity_type="claim",
            entity_id=caveat_id,
            details={"targets": removed},
        )
    session.flush()
    return removed


def mark_project_stale(session: Session, project_id: str, reason: str) -> list[str]:
    stale: list[str] = []
    for c in session.scalars(
        select(Claim).where(
            Claim.project_id == project_id, Claim.status.in_(("PROPOSED", "CONFIRMED"))
        )
    ):
        states.transition(
            session, "claim", c, c.id, "STALE", actor="system", details={"reason": reason}
        )
        c.stale_reason = reason
        stale.append(c.id)
    if stale:
        hashes = set(
            session.scalars(select(BulletClaim.text_hash).where(BulletClaim.claim_id.in_(stale)))
        )
        variant_ids = set(
            session.scalars(
                select(VariantBullet.variant_id).where(VariantBullet.text_hash.in_(hashes))
            )
        )
        for v in session.scalars(select(ResumeVariant).where(ResumeVariant.id.in_(variant_ids))):
            v.flagged = True
            v.flag_reason = f"uses STALE claims of {project_id}: {reason}"
    return stale


def stale_claim_ids(session: Session) -> set[str]:
    """Lookup for Phase 3: drafts citing any of these must be re-validated."""
    return set(session.scalars(select(Claim.id).where(Claim.status == "STALE")))


# ------------------------------------------------------------------------ coverage/evidence


@dataclass
class CoverageRow:
    line: int
    kind: str
    section: str
    project_id: str | None
    text: str
    claims: list[tuple[str, str]] = field(default_factory=list)  # (id, status)
    uncovered_numbers: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        if not any(s == "CONFIRMED" for _, s in self.claims):
            return "UNMAPPED"
        return "NUMBERS_UNBACKED" if self.uncovered_numbers else "OK"


def coverage(session: Session, variant_id: str) -> list[CoverageRow]:
    rows: list[CoverageRow] = []
    bullets = session.scalars(
        select(VariantBullet)
        .where(VariantBullet.variant_id == variant_id)
        .order_by(VariantBullet.line)
    )
    for b in bullets:
        linked = list(
            session.scalars(
                select(Claim)
                .join(BulletClaim, BulletClaim.claim_id == Claim.id)
                .where(BulletClaim.text_hash == b.text_hash)
                .order_by(Claim.id)
            )
        )
        confirmed_numbers: set[str] = set()
        for c in linked:
            if c.status == "CONFIRMED":
                confirmed_numbers |= validator.numbers(c.text)
        row = CoverageRow(
            b.line, b.kind, b.section, b.project_id, b.text, [(c.id, c.status) for c in linked]
        )
        row.uncovered_numbers = sorted(validator.numbers(b.text) - confirmed_numbers)
        rows.append(row)
    return rows


def evidence(session: Session, cfg: Config, skill: str) -> list[dict]:
    canonical = canonical_skill(cfg, skill) or skill.lower()
    q = (
        select(Claim, EvidenceSource)
        .join(ClaimSkill, ClaimSkill.claim_id == Claim.id)
        .join(EvidenceSource, EvidenceSource.id == Claim.source_id)
        .where(ClaimSkill.skill == canonical, Claim.status == "CONFIRMED")
        .order_by(Claim.id)
    )
    caveat_for, caveats = caveat_links(session)
    return [
        {
            "claim_id": c.id,
            "text": c.text,
            "kind": c.kind,
            "qualifier": c.qualifier,
            "project_id": c.project_id,
            "skill": canonical,
            "source_ref": c.source_ref,
            "source_kind": s.kind,
            "source_quote": c.source_quote,
            "is_caveat": c.id in caveat_for,
            "caveats": caveats.get(c.id, []),
        }
        for c, s in session.execute(q)
    ]
