"""Applications API and the digest on SYNTHETIC data."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from typer.testing import CliRunner

from ia import cli_apply, runner
from ia.api.app import create_app
from ia.apply import digest, pipeline
from ia.core.config import REPO_ROOT, load_config
from ia.core.db import session_scope
from ia.core.models import (
    Application,
    ApplicationAnswer,
    ApplicationEvent,
    Batch,
    EligibilityResult,
    MatchAssessment,
    Opportunity,
)
from ia.outreach import queue

from .test_apply import acfg, app_of, http, tcfg  # noqa: F401  (fixtures)
from .test_tailor import JOB


@pytest.fixture
def client(acfg):  # noqa: F811
    pipeline.advance(acfg, http())
    with session_scope(acfg) as s:
        pipeline._set(s, app_of(s), "READY", "system")
    return TestClient(create_app(acfg), base_url="http://127.0.0.1:8000")


def test_review_approve_fill_and_track(client, monkeypatch):
    opened = []
    monkeypatch.setattr(runner, "open_form", lambda cfg, i: opened.append(i) or 4)
    row = client.get("/applications").json()[0]
    url = f"/applications/{row['id']}"
    d = client.get(url).json()
    assert d["status"] == "READY" and d["fit"]["verdict"] == "UNCERTAIN" and d["to_answer"] == 4
    sha = d["resume"]["sha256"]
    pdf = client.get(f"{url}/resume", params={"sha256": sha})
    assert pdf.content.startswith(b"%PDF") and pdf.headers["content-type"] == "application/pdf"
    assert client.get(f"{url}/resume", params={"sha256": "0" * 64}).status_code == 409
    assert client.post(f"{url}/fill", json={}).status_code == 409 and opened == []
    assert client.post(f"{url}/approve", json={"sha256": "0" * 64}).status_code == 409
    assert client.post(f"{url}/approve", json={"sha256": sha}).json()["status"] == "APPROVED"
    assert client.post(f"{url}/fill", json={}).json() == {"pid": 4} and opened == [row["id"]]
    assert client.post(f"{url}/status", json={"status": "APPROVED"}).status_code == 422
    assert client.post(f"{url}/status", json={"status": "SUBMITTED"}).json()["submitted_at"]
    r = client.post(f"{url}/status",
                    json={"status": "INTERVIEW", "interview_at": "2027-01-10T10:00:00Z"})
    assert r.json()["interview_at"].startswith("2027-01-10")
    assert client.post(f"{url}/status", json={"status": "SKIPPED"}).status_code == 409


def test_owner_guard_and_sensitive_answers(client):
    d = client.get("/applications/1").json()
    by = {a["kind"]: a["id"] for a in d["answers"]}
    ok = client.patch(f"/applications/answers/{by['unknown']}", json={"answer": "vim"})
    assert ok.json()["answer"] == "vim"
    bad = client.patch(f"/applications/answers/{by['sensitive']}", json={"answer": "No"})
    assert bad.status_code == 409
    for headers in ({"Content-Type": "text/plain"},
                    {"Content-Type": "application/json", "Origin": "https://evil.test"}):
        r = client.post("/applications/1/approve", content="{}", headers=headers)
        assert r.status_code in (403, 415)
    assert client.get("/applications/99").status_code == 404
    assert client.get("/sources").status_code == 200
    assert client.get(f"/opportunities/{JOB}/fit").json()["variant"] == "main"


def test_digest_and_linking_an_email(client, acfg):  # noqa: F811
    with session_scope(acfg) as s:
        s.add(ApplicationEvent(kind="interview", sender="hr@acme.test", subject="Next steps",
                               gmail_message_id="g1", reason="invite you to an interview"))
    d = client.get("/digest").json()
    assert [x["company"] for x in d["ready"]] == ["Acme"] and len(d["unlinked"]) == 1
    with session_scope(acfg) as s:
        subject, body = digest.text(digest.build(s, acfg), acfg)
        assert "1 ready to approve" in subject and "Next steps" in body
        assert "process batch" in body
    r = client.post(f"/application-emails/{d['unlinked'][0]['event_id']}/assign",
                    json={"opportunity_id": JOB})
    assert r.json()["status"] == "INTERVIEW"
    with session_scope(acfg) as s:
        assert s.scalar(select(Application)).status == "INTERVIEW"


def test_interview_note_waits_for_the_interview(client, acfg):  # noqa: F811
    client.post("/applications/1/status", json={"status": "SUBMITTED"})
    url = "/applications/1/interview-note"
    r = client.post(url, json={"text": " Read their nginx post "})
    assert [n for n in r.json()["notes"] if n["step"] == "interview"] == [
        {"step": "interview", "text": "Read their nginx post"}]
    assert client.post(url, json={"text": "x" * 2001}).status_code == 422
    assert client.post("/applications/99/interview-note", json={"text": "x"}).status_code == 404

    def news():
        with session_scope(acfg) as s:
            return digest.text(digest.build(s, acfg), acfg) or ("", "")

    assert "nginx" not in news()[1]  # applied, no interview yet
    client.post("/applications/1/status", json={"status": "INTERVIEW"})
    assert "no time recorded. Read their nginx post" in news()[1]
    client.post("/applications/1/status",
                json={"status": "INTERVIEW", "interview_at": "2099-01-10T10:00:00Z"})
    subject, body = news()
    assert "1 in interviews" in subject and "/applications/1\n" in body
    assert "Sat 10 Jan, 15:30. Read their nginx post" in body  # the owner's time zone
    client.post("/applications/1/status",
                json={"status": "INTERVIEW", "interview_at": "2020-01-10T10:00:00Z"})
    assert "Record how it went" in news()[1] and "nginx" not in news()[1]
    notes = client.post(url, json={"text": " "}).json()["notes"]
    assert "interview" not in [n["step"] for n in notes]


def test_nothing_to_say_means_no_email(tcfg):  # noqa: F811
    with session_scope(tcfg) as s:
        s.expire_on_commit = False
        d = digest.build(s, tcfg)
        d.new_jobs = []
        assert digest.text(d, tcfg) is None


def test_new_jobs_that_fit_leaves_out_jobs_with_an_application(acfg):  # noqa: F811
    with session_scope(acfg) as s:
        s.get(Opportunity, JOB).deadline = queue.local_day_start(acfg).date() + timedelta(days=3)
        assert [x.opportunity_id for x in digest.build(s, acfg).new_jobs] == [JOB]
        app = pipeline.start(s, JOB, actor="owner")
        s.flush()
        d = digest.build(s, acfg)
        assert d.new_jobs == [] and [x.application_id for x in d.preparing] == [app.id]
        assert "Being prepared" in digest.text(d, acfg)[1]  # the email still tells about it
        assert [x.opportunity_id for x in d.deadlines] == [JOB]  # an open deadline still counts
        for status in ("READY", "APPROVED", "SUBMITTED", "INTERVIEW", "REJECTED", "SKIPPED"):
            app.status = status
            s.flush()
            assert digest.build(s, acfg).new_jobs == [], status


@pytest.mark.parametrize("rule, verdict, answer", [
    ("work_authorization", "INELIGIBLE", "likely_ineligible"),
    ("graduation_inferred", "UNCERTAIN", "likely_ineligible"),
    ("degree_level", "INELIGIBLE", "ineligible"),
    ("graduation_year", "UNCERTAIN", "unknown"),
    ("graduation_year", "ELIGIBLE", "eligible"),
])
def test_every_page_gives_the_same_eligibility(client, acfg, rule, verdict, answer):  # noqa: F811
    with session_scope(acfg) as s:
        e = s.get(EligibilityResult, JOB)
        e.verdict = verdict
        e.reasons_json = json.dumps([{"rule": rule, "verdict": verdict, "reason": "r",
                                      "quote": None}])  # fmt: skip
    row = next(o for o in client.get("/opportunities").json() if o["id"] == JOB)
    page = client.get(f"/opportunities/{JOB}").json()
    fit = client.get("/applications/1").json()["fit"]
    assert (row["eligibility"], page["eligibility"], page["decision"]["eligibility"],
            fit["eligibility"]) == (answer,) * 4  # fmt: skip
    assert row["verdict"] == verdict


def test_an_unchecked_job_has_no_eligibility(client, acfg):  # noqa: F811
    with session_scope(acfg) as s:
        s.delete(s.get(EligibilityResult, JOB))
    row = next(o for o in client.get("/opportunities").json() if o["id"] == JOB)
    assert row["verdict"] is None and row["eligibility"] is None


OFF = "[apply]\nenabled = false\n"
ON = "[apply]\nenabled = true\n"


@pytest.mark.parametrize(
    ("own", "args", "typed", "started"),
    [
        (None, [], "", 0),  # nothing configured
        ("[apply]\nmin_score = 60\n", [], "", 0),  # the table is there, the setting is not
        (OFF, [], "", 0),
        (ON, [], "", 1),
        (ON, ["--no-new"], "", 0),
        (ON, ["--new"], "", 1),  # already the owner's setting: nothing to ask
        (OFF, ["--new"], "y\n", 1),  # the deliberate exception, for this run only
        (OFF, ["--new"], "n\n", 0),
        (OFF, ["--new"], "", 0),  # a script cannot answer
    ],
)  # fmt: skip
def test_the_prepare_command_follows_the_setting(acfg, monkeypatch, own, args, typed, started):  # noqa: F811
    """The same rule as `ia daily`, read from real settings files."""
    folder = acfg.root / "config"
    shutil.copy(REPO_ROOT / "config" / "settings.example.toml", folder)
    if own is not None:
        (folder / "settings.toml").write_text(own, encoding="utf-8")
    acfg.apply = load_config(acfg.root).apply
    monkeypatch.setattr(cli_apply, "get_config", lambda: acfg)
    r = CliRunner().invoke(cli_apply.apply_app, ["prepare", *args], input=typed)
    asked = args == ["--new"] and own == OFF
    assert ("Automatic preparation is off" in r.output) == asked
    assert (r.exit_code == 0) == (not asked or typed == "y\n"), r.output
    with session_scope(acfg) as s:
        assert s.query(Application).count() == started
    if own:  # a run never changes the setting
        assert (folder / "settings.toml").read_text(encoding="utf-8") == own


@pytest.mark.parametrize("only", [False, True])
def test_a_job_the_owner_chose_is_prepared_with_the_setting_off(acfg, monkeypatch, only):  # noqa: F811
    acfg.apply.enabled = False
    monkeypatch.setattr(cli_apply, "get_config", lambda: acfg)
    run = CliRunner()
    assert run.invoke(cli_apply.apply_app, ["start", str(JOB)]).exit_code == 0
    with session_scope(acfg) as s:
        app_id = app_of(s).id
        assert not json.loads(app_of(s).notes_json) and s.query(ApplicationAnswer).count() == 0
    args = ["prepare", *(["--only", str(app_id)] if only else [])]
    for _ in range(2):  # begun applications go on in every later run too
        r = run.invoke(cli_apply.apply_app, args)
        assert r.exit_code == 0 and json.loads(r.output)["started"] == [], r.output
    with session_scope(acfg) as s:
        assert s.query(Application).count() == 1 and s.query(ApplicationAnswer).count() > 0
        assert s.query(Batch).count() > 0
    assert run.invoke(cli_apply.apply_app, ["prepare", "--only", str(app_id), "--new"]
                      ).exit_code == 1  # fmt: skip


def test_one_job_abroad_after_every_three_nearby():
    assert pipeline.mix([1, 2, 3, 4], ["a", "b", "c"]) == [1, 2, 3, "a", 4, "b", "c"]
    assert pipeline.mix([], ["a", "b"]) == ["a", "b"]


def test_apply_next_ranks_and_counts(acfg):  # noqa: F811
    with session_scope(acfg) as s:
        o = s.get(Opportunity, JOB)
        o.location = "Pune, India"
        d = digest.build(s, acfg)
        assert [x.opportunity_id for x in d.next_up] == [JOB]
        assert (d.applied_today, d.daily_target) == (0, 2)
        assert "Apply to these next (0 of 2 today)" in digest.text(d, acfg)[1]
        o.location = "Berlin"  # abroad: a strong match or the owner's shortlist
        m, el = s.get(MatchAssessment, JOB), s.get(EligibilityResult, JOB)
        el.reasons_json = json.dumps([{"rule": "location", "verdict": "UNCERTAIN",
                                       "reason": "x", "quote": None}])  # fmt: skip
        m.score = pipeline.STRONG - 1
        assert pipeline.next_up(s, acfg) == []
        m.score = pipeline.STRONG
        assert "abroad, says nothing about visas" in pipeline.next_up(s, acfg)[0][2]
        el.reasons_json = el.reasons_json.replace("location", "export_control")
        assert pipeline.next_up(s, acfg) == []
        o.status = "SHORTLISTED"
        assert "abroad" in pipeline.next_up(s, acfg)[0][2]
        el.reasons_json = json.dumps([{"rule": "work_authorization", "verdict": "UNCERTAIN",
                                       "reason": "x", "quote": None}])  # fmt: skip
        assert pipeline.next_up(s, acfg) == []  # probably ruled out
        app = pipeline.start(s, JOB, actor="owner")
        s.flush()
        pipeline.owner_status(s, app.id, "SUBMITTED")
        s.flush()
        assert digest.build(s, acfg).applied_today == 1
        midnight = queue.local_day_start(acfg)  # the owner's, not UTC's
        for minutes, counted in ((1, 1), (-1, 0)):
            app.submitted_at = (midnight + timedelta(minutes=minutes)).astimezone(UTC)
            s.flush()
            assert digest.build(s, acfg).applied_today == counted


def test_drafts_are_listed_and_job_alerts_are_not_unlinked_mail(acfg):  # noqa: F811
    from ia.core.models import Outreach

    from .test_outreach import add_pat

    with session_scope(acfg) as s:
        for i, sender in enumerate(("jobalerts-noreply@linkedin.com", "hr@acme.test")):
            s.add(ApplicationEvent(kind="ambiguous", sender=sender, subject=f"Mail {i}",
                                   gmail_message_id=f"g{i}", reason="which job?"))
        pat = add_pat(s, "lee@beta.test", "Lee Ray", "Beta Labs")
        s.add(Outreach(kind="speculative", status="DRAFTED", company_name="Beta Labs",
                       contact_id=pat.id))  # fmt: skip
        s.flush()
        d = digest.build(s, acfg)
        assert [m.subject for m in d.unlinked] == ["Mail 1"]
        subject, body = digest.text(d, acfg)
        assert "1 emails to approve" in subject and "- Beta Labs" in body
