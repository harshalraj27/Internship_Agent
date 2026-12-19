"""Tailored resumes (decision 031) on SYNTHETIC data: truth rules, rendering, PDF checks and
approval of one exact PDF."""

import copy
import json

import pytest
from pypdf import PdfReader
from sqlalchemy import select

from ia.core.ai import claude_batch
from ia.core.ai.base import Backend, DataClassViolation, check_allowed, get_spec
from ia.core.ai.schemas import ResumeTailorOutput
from ia.core.db import session_scope
from ia.core.models import (
    AuditLog,
    Batch,
    BulletClaim,
    Claim,
    ClaimCaveat,
    ClaimSkill,
    EvidenceSource,
    Opportunity,
    ResumeVersion,
    VariantBullet,
)
from ia.profile import pdf_checks, tailor, variants
from ia.profile import projects as projects_mod
from tests.profile_env import make_profile_cfg

JD = "SYNTHETIC job. You must know Python and FastAPI. Kubernetes is a plus. Build scalable APIs."
JOB = 7

RESUME = r"""\documentclass[letterpaper]{article}
\usepackage[empty]{fullpage}
\usepackage[hidelinks]{hyperref}
\ifdefined\pdfgentounicode
  \input{glyphtounicode}
\fi
\newcommand{\resumeItem}[1]{\item #1}
\newcommand{\resumeSubheading}[4]{\item \textbf{#1} \hfill #2 \\ #3 \hfill #4}
\newcommand{\resumeProjectHeading}[2]{\item #1 \hfill #2}
\newcommand{\resumeSubHeadingListStart}{\begin{itemize}}
\newcommand{\resumeSubHeadingListEnd}{\end{itemize}}
\newcommand{\resumeItemListStart}{\begin{itemize}}
\newcommand{\resumeItemListEnd}{\end{itemize}}
\begin{document}
\begin{center}
Test Person \\ \href{mailto:test@example.com}{test@example.com}
\end{center}
\section{Education}
\resumeSubHeadingListStart
\resumeSubheading
{Example University}
{July 2024 -- June 2028}
{B.Tech in Testing \hfill CGPA: 9.10/10.0}
{}
\resumeSubHeadingListEnd
\section{Projects}
\resumeSubHeadingListStart
\resumeProjectHeading
{\textbf{Widget Tracker} $|$ \emph{Python, Docker}}
{}
\resumeItemListStart
\resumeItem{Built a \textbf{FastAPI} service that tracked widgets.}
\resumeItem{Reached \textbf{90\%} accuracy on the widget set.}
\resumeItemListEnd
\resumeProjectHeading
{\textbf{Gadget Parser} $|$ \emph{C++}}
{}
\resumeItemListStart
\resumeItem{Wrote a parser for gadget files.}
\resumeItemListEnd
\resumeSubHeadingListEnd
\section{Technical Skills}
\begin{itemize}
\item \textbf{Languages:} Python, C++
\end{itemize}
\end{document}
"""
PROJECTS = """projects:
  - {id: widget, name: Widget Tracker, status: completed, kind: project, on_resume: true,
     aliases: [Widget Tracker], blocked_metrics: ["95%"]}
  - {id: gadget, name: Gadget Parser, status: ended, kind: project, on_resume: true,
     aliases: [Gadget Parser]}
"""
CLAIMS = [  # id, project, text, skills, status
    ("W1", "widget", "Built a FastAPI service that tracked widgets.", ["fastapi"], "CONFIRMED"),
    ("W2", "widget", "Reached 90% accuracy on the widget set.", [], "CONFIRMED"),
    ("W3", "widget", "The FastAPI service is written in Python with 42 tests.",
     ["fastapi", "python"], "CONFIRMED"),
    ("W4", "widget", "The widget set is small, so results may not carry over.", [], "CONFIRMED"),
    ("W5", "widget", "The service ran on Kubernetes.", ["kubernetes"], "PROPOSED"),
    ("G1", "gadget", "Wrote a parser for gadget files.", [], "CONFIRMED"),
    ("E1", None, "B.Tech at Example University, July 2024 to June 2028.", [], "CONFIRMED"),
    ("P1", None, "Programming languages: Python, C++.", ["python", "c++"], "CONFIRMED"),
]  # fmt: skip


@pytest.fixture
def tcfg(cfg, tmp_path):
    c = make_profile_cfg(cfg, tmp_path)
    (c.config_dir / "projects.yaml").write_text(PROJECTS, encoding="utf-8")
    (c.resumes_dir / "main.tex").write_bytes(RESUME.replace("\n", "\r\n").encode())
    jd = c.data_dir / "jd.txt"
    jd.write_text(JD, encoding="utf-8")
    with session_scope(c) as s:
        projects_mod.sync_db(s, c)
        variants.ingest(s, c)
        src = EvidenceSource(kind="resume", ref="synthetic", path="x", content_hash="h")
        s.add(src)
        s.flush()
        for cid, pid, text, skills, status in CLAIMS:
            s.add(Claim(id=cid, project_id=pid, kind="project" if pid else "skill", text=text,
                        status=status, source_id=src.id, source_ref="synthetic",
                        source_quote=text))  # fmt: skip
            s.flush()
            s.add_all(ClaimSkill(claim_id=cid, skill=k) for k in skills)
        s.add(ClaimCaveat(caveat_id="W4", target_id="W2"))
        back = {"FastAPI": "W1", "90%": "W2", "gadget files": "G1", "Languages": "P1",
                "Example University": "E1", "Widget Tracker": "W1", "Gadget Parser": "G1"}
        for b in s.scalars(select(VariantBullet)):
            for needle, cid in back.items():
                if needle in b.text:
                    s.add(BulletClaim(text_hash=b.text_hash, claim_id=cid))
        s.add(Opportunity(id=JOB, dedupe_key="k", company_name="Acme", title="Intern",
                          location="India", role_family="sde", jd_path=str(jd), jd_hash="h",
                          status="NEW"))  # fmt: skip
    return c


def line_of(text: str) -> int:
    return next(n for n, ln in enumerate(RESUME.split("\n"), 1) if text in ln)


FASTAPI, ACC, GADGET = line_of("tracked widgets"), line_of("accuracy"), line_of("gadget files")


def keep(n):
    return {"source_line": n, "text": None, "claim_ids": [], "reason": None}


def reword(n, text, claims):
    return {"source_line": n, "text": text, "claim_ids": claims, "reason": "relevant"}


def output(*widget):
    return {
        "requirements": [
            {"quote": "You must know Python and FastAPI", "kind": "required",
             "coverage": "full", "claim_ids": ["W3"], "gap": None},
            {"quote": "Kubernetes is a plus", "kind": "preferred", "coverage": "none",
             "claim_ids": [], "gap": "no claim"},
        ],
        "projects": [
            {"id": "gadget", "bullets": [keep(GADGET)]},
            {"id": "widget", "bullets": list(widget) or [keep(ACC), keep(FASTAPI)]},
        ],
    }  # fmt: skip


GOOD = reword(FASTAPI, "Built a **FastAPI** service in Python with 42 tests.", ["W1", "W3"])


def errors(tcfg, out):
    with session_scope(tcfg) as s:
        inp = tailor.build_input(s, tcfg, JOB, "main")
    return " / ".join(tailor.check(inp, ResumeTailorOutput.model_validate(out)))


def run_batch(tcfg, out):
    with session_scope(tcfg) as s:
        batch = tailor.export(s, tcfg, JOB, "main")
    row = json.dumps({"task_id": "T001", "output": out})
    (tcfg.batches_dir / batch.id / "outputs.jsonl").write_text(row + "\n", encoding="utf-8")
    with session_scope(tcfg) as s:
        return batch.id, claude_batch.import_batch(s, tcfg, batch.id)


# ---------------------------------------------------------------------------- truth rules


def test_personal_task_never_goes_to_a_free_api():
    with pytest.raises(DataClassViolation):
        check_allowed(get_spec("resume_tailor"), Backend.FREE_API)


def test_input_has_only_usable_confirmed_claims(tcfg):
    with session_scope(tcfg) as s:
        inp = tailor.build_input(s, tcfg, JOB, "main")
    assert [c.id for c in inp.claims] == ["E1", "G1", "P1", "W1", "W2", "W3"]  # no W4, W5
    assert next(c for c in inp.claims if c.id == "W2").caveats == [CLAIMS[3][2]]
    assert inp.fixed_claim_ids == ["E1", "G1", "P1", "W1"]


def test_keeping_reordering_and_supported_rewording_pass(tcfg):
    assert errors(tcfg, output()) == ""
    assert errors(tcfg, output(GOOD)) == ""


@pytest.mark.parametrize(
    ("text", "claims", "error"),
    [
        ("Built a FastAPI service with 43 tests.", ["W1", "W3"], "numbers not in a cited claim"),
        ("Built a FastAPI service with 42 tests.", ["W1"], "numbers not in a cited claim"),
        ("Built a FastAPI service on Kubernetes.", ["W1"], "skills not in a cited claim"),
        ("Built a FastAPI service on Kubernetes.", ["W1", "W5"], "not confirmed claims"),
        ("Built a FastAPI service.", [], "must cite confirmed claims"),
        ("Built a parser.", ["G1"], "claim of another project"),
        ("Reached 95% accuracy.", ["W2"], "blocked metric"),
        ("Reached 90% accuracy, better than others.", ["W2"], "may not be compared"),
        ("Currently building a FastAPI service.", ["W1"], "project is completed"),
        ("Built a FastAPI\u200b service.", ["W1"], "unsupported characters"),
        ("Built a **FastAPI service.", ["W1"], "paired ** marks"),
    ],
)
def test_unsupported_wording_is_rejected(tcfg, text, claims, error):
    assert error in errors(tcfg, output(reword(FASTAPI, text, claims)))


def test_requirements_and_structure_are_checked(tcfg):
    bad = output()
    bad["requirements"][0]["quote"] = "You must know Rust"
    bad["requirements"][1]["coverage"] = "partial"
    e = errors(tcfg, bad)
    assert "quote not found" in e and "claim_ids must be empty exactly" in e
    missing = output()
    missing["projects"].pop()
    assert "projects must be exactly" in errors(tcfg, missing)
    assert "source_line must be one of" in errors(tcfg, output(keep(GADGET)))
    assert "source_line must be one of" in errors(tcfg, output(keep(ACC), keep(ACC)))


def test_word_review_separates_risky_words_from_phrasing():
    old, claims = "Built a service.", ["Built a service that stores data, improving recall."]
    new = "Shipped a scalable service storing data through Terraform, which improved recall."
    flagged, other = tailor.review_words(new, old, claims, "We want Terraform.")
    assert flagged == ["shipped (strong claim)", "scalable (strong claim)",
                       "terraform (from the job description)"]  # fmt: skip
    assert other == ["through"]  # "storing"/"improved" are in the claims in another form


# --------------------------------------------------------------------------------- render


def test_render_moves_only_bullets_and_projects(tcfg):
    raw = output(reword(FASTAPI, "Used 100% of R&D_x #1 {a} ~b.", ["W1"]))
    out = ResumeTailorOutput.model_validate(raw)
    aliases = tailor._aliases(tcfg)
    tex = tailor.render(RESUME, tailor.find_blocks(RESUME, aliases), out)
    assert tex.index("Gadget Parser") < tex.index("Widget Tracker")
    assert r"\resumeItem{Used 100\% of R\&D\_x \#1 \{a\} \textasciitilde{}b.}" in tex
    assert "accuracy" not in tex  # left out
    moved = tex.replace(tailor.LAYOUT + "\n", "").split("\n")
    changed = set(RESUME.split("\n")) ^ set(moved)
    assert all("resumeItem{" in ln for ln in changed)  # headings, dates, skills are untouched


# ---------------------------------------------------------------- build, approval, safeguards


@pytest.fixture
def fake_pdf(monkeypatch):
    """No Tectonic: every build writes different bytes; `fails` is what the PDF checks find."""
    state = {"n": 0, "fails": []}

    def compile_(tex, outdir):
        state["n"] += 1
        pdf = outdir / "draft.pdf"
        pdf.write_bytes(b"%PDF " + str(state["n"]).encode())
        return pdf, ""

    monkeypatch.setattr(variants, "run_tectonic", compile_)
    monkeypatch.setattr(pdf_checks, "check", lambda pdf, tex: (list(state["fails"]), []))
    return state


def approve(tcfg, sha):
    with session_scope(tcfg) as s:
        return tailor.approve(s, tcfg, JOB, sha)


def status(tcfg):
    with session_scope(tcfg) as s:
        return tailor.status(s, tcfg, JOB)


def test_approval_is_for_one_exact_pdf(tcfg, fake_pdf):
    run_batch(tcfg, output(GOOD))
    b = tailor.build(tcfg, JOB)
    assert status(tcfg)[0] == "DRAFT"
    with pytest.raises(tailor.TailorError, match="not the one you reviewed"):
        approve(tcfg, "0" * 64)
    final = approve(tcfg, b.pdf_sha256)
    assert final.read_bytes() == b.pdf.read_bytes() and status(tcfg) == ("APPROVED", [])
    with session_scope(tcfg) as s:
        row = s.scalar(select(AuditLog).where(AuditLog.action == "tailored_resume_approve"))
        assert (row.actor, row.after) == ("owner", b.pdf_sha256)

    final.write_bytes(b"%PDF changed copy")
    assert status(tcfg)[0] == "APPROVAL INVALID"
    final.write_bytes(b.pdf.read_bytes())
    assert status(tcfg)[0] == "APPROVED"
    b.pdf.write_bytes(b"%PDF edited by hand")
    assert status(tcfg)[0] == "APPROVAL INVALID"
    with pytest.raises(tailor.TailorError, match="changed after it was built"):
        approve(tcfg, b.pdf_sha256)


def test_rebuild_invalidates_the_approval(tcfg, fake_pdf):
    run_batch(tcfg, output())
    final = approve(tcfg, tailor.build(tcfg, JOB).pdf_sha256)
    tailor.build(tcfg, JOB)
    assert status(tcfg)[0] == "APPROVAL INVALID"
    assert not final.exists() and final.with_name(f"superseded-{final.name}").exists()


def test_failed_pdf_check_blocks_approval(tcfg, fake_pdf):
    run_batch(tcfg, output())
    fake_pdf["fails"] = ["hidden content: white or near-white text"]
    b = tailor.build(tcfg, JOB)
    assert "BLOCKED" in b.report.read_text(encoding="utf-8")
    with pytest.raises(tailor.TailorError, match="near-white"):
        approve(tcfg, b.pdf_sha256)
    assert status(tcfg)[0] == "BLOCKED"


def test_failed_compile_leaves_no_old_draft(tcfg, fake_pdf, monkeypatch):
    run_batch(tcfg, output())
    old = tailor.build(tcfg, JOB)
    monkeypatch.setattr(variants, "run_tectonic", lambda tex, outdir: (None, "! error"))
    with pytest.raises(tailor.TailorError, match="compile failed"):
        tailor.build(tcfg, JOB)
    assert not old.pdf.exists() and status(tcfg)[0] == "BLOCKED"


def test_failed_batch_never_falls_back_to_an_older_result(tcfg, fake_pdf):
    run_batch(tcfg, output())
    b = tailor.build(tcfg, JOB)
    _, report = run_batch(tcfg, output(reword(FASTAPI, "Served 9000 users.", ["W1"])))
    assert report.invalid == 1
    with pytest.raises(tailor.TailorError, match="is INVALID"):
        tailor.build(tcfg, JOB)
    with pytest.raises(tailor.TailorError, match="is INVALID"):
        approve(tcfg, b.pdf_sha256)


def test_changed_evidence_invalidates_an_approved_resume(tcfg, fake_pdf):
    run_batch(tcfg, output(GOOD))
    approve(tcfg, tailor.build(tcfg, JOB).pdf_sha256)
    with session_scope(tcfg) as s:
        s.get(Claim, "W3").status = "STALE"
    label, why = status(tcfg)
    assert label == "APPROVAL INVALID" and "W3" in " ".join(why)


def test_changed_resume_or_jd_needs_a_new_batch(tcfg, fake_pdf):
    run_batch(tcfg, output())
    (tcfg.data_dir / "jd.txt").write_text(JD + " Rust too.", encoding="utf-8")
    with pytest.raises(tailor.TailorError, match="job description"):
        tailor.build(tcfg, JOB)


def test_report_shows_diff_evidence_gaps_and_caveats(tcfg, fake_pdf):
    run_batch(tcfg, output(GOOD, keep(ACC)))
    text = tailor.build(tcfg, JOB).report.read_text(encoding="utf-8")
    assert "Before: Built a FastAPI service that tracked widgets." in text
    assert "After: Built a FastAPI service in Python with 42 tests." in text
    assert "Evidence W3: The FastAPI service is written in Python with 42 tests." in text
    assert f"Caveat to be ready for: {CLAIMS[3][2]}" in text
    assert "No evidence: Kubernetes is a plus" in text
    assert "Check your own wording" not in text
    assert "| required | 1 | 1 | 0 | 0 |" in text


def test_existing_workflow_data_is_untouched(tcfg, fake_pdf):
    before = {p: p.read_bytes() for p in tcfg.resumes_dir.iterdir()}
    run_batch(tcfg, output(GOOD))
    approve(tcfg, tailor.build(tcfg, JOB).pdf_sha256)
    assert {p: p.read_bytes() for p in tcfg.resumes_dir.iterdir()} == before
    with session_scope(tcfg) as s:  # outreach attaches from resume_versions: nothing added there
        assert s.scalars(select(ResumeVersion)).all() == []
        assert [b.task_type for b in s.scalars(select(Batch))] == ["resume_tailor"]


# ----------------------------------------------------------------------------- PDF checks


def tiny_pdf(path, content: str, extra: str = ""):
    """A one-page PDF with this content stream, written by hand."""
    objs = [
        "<</Type/Catalog/Pages 2 0 R>>",
        "<</Type/Pages/Kids[3 0 R]/Count 1>>",
        "<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Contents 4 0 R/Resources"
        f"<</Font<</F 5 0 R>>{extra}>>>>",
        f"<</Length {len(content)}>>stream\n{content}\nendstream",
        "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    data, offs = "%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        offs.append(len(data))
        data += f"{n} 0 obj{o}endobj\n"
    xref = len(data)
    data += "xref\n0 6\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offs)
    data += f"trailer<</Size 6/Root 1 0 R>>\nstartxref\n{xref}\n%%EOF"
    path.write_bytes(data.encode("latin-1"))
    return PdfReader(str(path))


@pytest.mark.parametrize(
    ("content", "extra", "found"),
    [
        ("BT /F 10 Tf 50 700 Td (ok) Tj ET", "", []),
        ("q 1 g Q BT /F 10 Tf 50 700 Td (ok) Tj ET", "", []),  # colour restored before the text
        ("BT /F 10 Tf 3 Tr 50 700 Td (x) Tj ET", "", ["invisible text (render mode)"]),
        ("1 1 1 rg BT /F 10 Tf 50 700 Td (x) Tj ET", "", ["white or near-white text"]),
        ("0 0 0 0 k BT /F 10 Tf 50 700 Td (x) Tj ET", "", ["white or near-white text"]),
        ("BT /F 1 Tf 50 700 Td (x) Tj ET", "", ["text smaller than 4 pt"]),
        ("BT /F 10 Tf 50 -90 Td (x) Tj ET", "", ["text outside the page"]),
        ("/G gs BT /F 10 Tf 50 700 Td (x) Tj ET", "/ExtGState<</G<</ca 0>>>>",
         ["transparent content"]),
    ],
)  # fmt: skip
def test_hidden_text_is_found(tmp_path, content, extra, found):
    assert pdf_checks.hidden_text(tiny_pdf(tmp_path / "t.pdf", content, extra)) == found


def test_missing_or_reordered_text_is_found():
    good = "Education Example University | July 2024 – June 2028 B.Tech in Testing CGPA: 9.10/10.0 "
    rest = ("Projects Widget Tracker GitHub Python, Docker – Built a FastAPI service that tracked "
            "wid-\ngets. Reached 90% accuracy on the widget set. Gadget Parser C++ Wrote a parser "
            "for gadget files. Technical Skills Languages: Python, C++")  # fmt: skip
    assert pdf_checks.order_errors(good + rest, RESUME, "t") == []
    split = good.replace(" | July 2024 – June 2028", "") + rest + " July 2024 – June 2028"
    assert "Example University" in pdf_checks.order_errors(split, RESUME, "t")[0]


@pytest.mark.skipif(variants.tectonic_exe() is None, reason="Tectonic is not installed")
def test_real_pdf_passes_every_check(tcfg):
    out = copy.deepcopy(output(GOOD, keep(ACC)))
    run_batch(tcfg, out)
    b = tailor.build(tcfg, JOB)
    assert b.failures == []
    assert approve(tcfg, b.pdf_sha256).exists() and status(tcfg) == ("APPROVED", [])


def test_approve_command_needs_the_typed_hash(tcfg, fake_pdf, monkeypatch):
    from typer.testing import CliRunner

    from ia import cli_profile

    monkeypatch.setattr(cli_profile, "get_config", lambda: tcfg)
    run_batch(tcfg, output())
    sha = tailor.build(tcfg, JOB).pdf_sha256

    def run(typed):
        return CliRunner().invoke(cli_profile.resume_app, ["approve", str(JOB)], input=typed + "\n")

    assert "not approved" in run("yes").output and status(tcfg)[0] == "DRAFT"
    assert "APPROVED" in run(sha[:8]).output and status(tcfg)[0] == "APPROVED"
    fake_pdf["fails"] = ["2 pages, expected 1"]
    blocked = run(sha[:8])
    assert blocked.exit_code == 1 and "2 pages" in blocked.output


# -------------------------------------------------------------- changes made outside the CLI


def edit_db(tcfg, fn):
    with session_scope(tcfg) as s:
        fn(s)


def edit_text(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


OUTSIDE = {
    "draft pdf": lambda c, d: (d / "draft.pdf").write_bytes(b"%PDF other"),
    "draft pdf deleted": lambda c, d: (d / "draft.pdf").unlink(),
    "draft tex": lambda c, d: edit_text(d / "draft.tex", "42 tests", "43 tests"),
    "approved copy deleted": lambda c, d: next(d.glob("resume-*.pdf")).unlink(),
    "base resume": lambda c, d: edit_text(c.resumes_dir / "main.tex", "Languages:", "Langs:"),
    "base resume deleted": lambda c, d: (c.resumes_dir / "main.tex").unlink(),
    "variant removed": lambda c, d: (c.config_dir / "variants.yaml").write_text("variants: []"),
    "project status": lambda c, d: edit_text(
        c.config_dir / "projects.yaml", "status: completed", "status: in_progress"),
    "projects.yaml broken": lambda c, d: (c.config_dir / "projects.yaml").write_text("projects: 3"),
    "claim reworded": lambda c, d: edit_db(
        c, lambda s: setattr(s.get(Claim, "W3"), "text", "Uses FastAPI and Python, 42 tests.")),
    "claim rejected": lambda c, d: edit_db(
        c, lambda s: setattr(s.get(Claim, "W1"), "status", "REJECTED")),
    "skills line claim stale": lambda c, d: edit_db(
        c, lambda s: setattr(s.get(Claim, "P1"), "status", "STALE")),
    "caveat added": lambda c, d: edit_db(
        c, lambda s: s.add(ClaimCaveat(caveat_id="W4", target_id="W3"))),
    "job deleted": lambda c, d: (c.data_dir / "jd.txt").unlink(),
}  # fmt: skip


@pytest.mark.parametrize("change", OUTSIDE)
def test_outside_change_invalidates_approval(tcfg, fake_pdf, change):
    run_batch(tcfg, output(GOOD, keep(ACC)))
    b = tailor.build(tcfg, JOB)
    approve(tcfg, b.pdf_sha256)
    assert status(tcfg) == ("APPROVED", [])
    OUTSIDE[change](tcfg, tailor.folder(tcfg, JOB))
    label, why = status(tcfg)
    assert label == "APPROVAL INVALID" and why
    if change != "approved copy deleted":  # that one may be approved again: the draft is intact
        with pytest.raises(tailor.TailorError):
            approve(tcfg, b.pdf_sha256)


def test_swapped_pdf_cannot_be_vouched_for_by_files(tcfg, fake_pdf):
    """Only the audit log says what was built; a file next to the PDF cannot."""
    run_batch(tcfg, output(GOOD))
    b = tailor.build(tcfg, JOB)
    fake = b"%PDF swapped"
    b.pdf.write_bytes(fake)
    from ia.core.hashing import sha256_hex

    with pytest.raises(tailor.TailorError, match="changed after it was built"):
        approve(tcfg, sha256_hex(fake))


def test_restored_older_approved_pdf_stays_invalid_after_a_rebuild(tcfg, fake_pdf):
    run_batch(tcfg, output())
    old = tailor.build(tcfg, JOB)
    data = old.pdf.read_bytes()
    final = approve(tcfg, old.pdf_sha256)
    tailor.build(tcfg, JOB)
    old.pdf.write_bytes(data)
    final.write_bytes(data)
    assert status(tcfg)[0] == "APPROVAL INVALID"


def test_unmapped_fixed_line_blocks(tcfg):
    """Lines the tool copies unchanged (skills, education) need evidence too."""
    with session_scope(tcfg) as s:
        s.query(BulletClaim).filter_by(claim_id="P1").delete()
    with session_scope(tcfg) as s, pytest.raises(tailor.TailorError, match="no confirmed claim"):
        tailor.build_input(s, tcfg, JOB, "main")


def test_report_questions_the_owners_own_wording(tcfg, fake_pdf):
    """Unchanged bullets are reviewed too: their claims may say less than they do."""
    with session_scope(tcfg) as s:
        s.get(Claim, "W1").text = "Built a service with FastAPI."
        s.get(Claim, "W2").text = "Measured accuracy on the widget set."
    run_batch(tcfg, output())
    text = tailor.build(tcfg, JOB).report.read_text(encoding="utf-8")
    assert "Check your own wording:** 90 (number not in its claims)" in text
