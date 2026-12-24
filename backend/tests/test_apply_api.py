"""Applications API and the digest on SYNTHETIC data."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from ia import runner
from ia.api.app import create_app
from ia.apply import digest, pipeline
from ia.core.db import session_scope
from ia.core.models import Application, ApplicationEvent, EligibilityResult, Opportunity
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
