"""The whole path on SYNTHETIC data, through the real `ia daily`: a new posting on a job board
becomes a prepared application, the owner is told, approves, submits, and Gmail does the rest."""

from __future__ import annotations

import json
import shutil
import time
from email import policy
from email.parser import BytesParser

import httpx
import yaml
from sqlalchemy import select

from ia.apply import pipeline
from ia.core.ai import claude_run
from ia.core.config import REPO_ROOT
from ia.core.db import session_scope
from ia.core.hashing import sha256_hex
from ia.core.models import Application, Batch, Opportunity
from ia.discovery import daily
from ia.outreach import gmail, send

from .fake_gmail import FakeGmail
from .test_apply import FORM, fake_build, fake_claude, tcfg  # noqa: F401  (fixture)
from .test_tailor import JOB

ME = "owner@test.example"
JD = """<p>About the role: we are hiring a backend engineering intern for Summer 2027.</p>
<p>Requirements: You must know Python and FastAPI. You will build scalable APIs with our team.</p>
<p>The position is remote in India. Apply by 30 June 2027.</p>"""
JOBS = {"jobs": [{"id": 501, "title": "Backend Engineering Intern (Summer 2027)",
                  "location": {"name": "Remote, India"}, "content": JD,
                  "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/501"}]}  # fmt: skip


def net(req: httpx.Request) -> httpx.Response:
    if req.url.host == "boards-api.greenhouse.io" and "/boards/acme/jobs" in req.url.path:
        return httpx.Response(200, json=FORM if req.url.path.endswith("/501") else JOBS)
    return httpx.Response(404)


def test_from_a_new_posting_to_an_interview(tcfg, monkeypatch):  # noqa: F811
    cfg = tcfg
    cfg.apply.run_claude = cfg.apply.enabled = True  # both are off unless the owner sets them
    st = yaml.safe_load((REPO_ROOT / "config" / "discovery.yaml").read_text(encoding="utf-8"))
    st["seed_boards"] = []
    (cfg.config_dir / "discovery.yaml").write_text(yaml.safe_dump(st), encoding="utf-8")
    (cfg.config_dir / "companies.yaml").write_text(
        "companies:\n  - {id: acme, name: Acme, ats: {kind: greenhouse, token: acme}}\n",
        encoding="utf-8")  # fmt: skip
    if not (cfg.config_dir / "scoring.yaml").exists():
        shutil.copy(REPO_ROOT / "config" / "scoring.yaml", cfg.config_dir / "scoring.yaml")
    (cfg.resumes_dir / "main.pdf").write_bytes(b"%PDF-1.4 SYNTHETIC\n%%EOF\n")
    monkeypatch.setenv("IA_OWNER_ADDRESS", ME)
    with session_scope(cfg) as s:
        s.get(Opportunity, JOB).status = "SKIPPED"  # the fixture's own job
    box = FakeGmail(ME)
    monkeypatch.setattr(gmail, "Gmail", lambda *a, **k: box)
    monkeypatch.setattr(send, "approve_and_send", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(claude_run, "ask", lambda cfg: fake_claude)
    fake_build(monkeypatch)

    def day(**kw):
        with httpx.Client(transport=httpx.MockTransport(net)) as http:
            r = daily.run(cfg, gmail_ok=True, http=http, **kw)
        assert r["errors"] == [], r["errors"]
        return r["steps"]

    steps = day()
    assert steps["applications"]["started"] == ["Acme, Backend Engineering Intern (Summer 2027)"]
    assert steps["claude"]["applications"]["ready"] == steps["applications"]["started"]

    # one email, to the owner only
    [told] = [BytesParser(policy=policy.default).parsebytes(m["raw"]) for m in box.sent]
    assert told["To"] == ME and "1 ready to approve" in told["Subject"]
    assert "Backend Engineering Intern" in told.get_content()

    # the same day again prepares nothing twice
    with session_scope(cfg) as s:
        batches = len(s.scalars(select(Batch)).all())
    day(force=True)
    with session_scope(cfg) as s:
        assert len(s.scalars(select(Batch)).all()) == batches
        app = s.scalar(select(Application))
        opp = s.get(Opportunity, app.opportunity_id)
        assert app.status == "READY" and str(opp.deadline) == "2027-06-30"
        # approval is the owner's, for one exact PDF
        pdf, kind, _ = pipeline.resume(s, cfg, app)
        assert kind == "tailored"
        pipeline.approve(s, cfg, app.id, sha256_hex(pdf.read_bytes()))

    at = int(time.time() * 1000)  # the daily email lists only what is new since the last run
    box.receive_mail("Acme <no-reply@us.greenhouse-mail.io>", "Thank you for applying to Acme",
                     "Hi Test, we received your application for the Backend Engineering Intern "
                     "(Summer 2027) role at Acme.", at)  # fmt: skip
    day(force=True)
    with session_scope(cfg) as s:
        app = s.scalar(select(Application))
        assert app.status == "SUBMITTED" and app.submitted_at is not None

    box.receive_mail("Acme Recruiting <no-reply@us.greenhouse-mail.io>", "Interview with Acme",
                     "Hi Test, we would like to invite you to an interview for the Backend "
                     "Engineering Intern (Summer 2027) role at Acme.", at + 1000)  # fmt: skip
    steps = day(force=True)
    with session_scope(cfg) as s:
        assert s.scalar(select(Application)).status == "INTERVIEW"
    last = BytesParser(policy=policy.default).parsebytes(box.sent[-1]["raw"])
    assert "Interview with Acme" in last.get_content() and last["To"] == ME
    assert json.dumps(steps, default=str)
    assert all(m["To"] == ME for m in (
        BytesParser(policy=policy.default).parsebytes(x["raw"]) for x in box.sent))  # fmt: skip
