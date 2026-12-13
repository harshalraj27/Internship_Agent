"""Dashboard step 2 (decision 026): manual outreach log, cross-channel duplicate warning, skip
reasons, reply outcomes, follow-ups due, edit preview, company timeline, Gmail re-connect.
SYNTHETIC data and a fake Gmail; nothing is sent."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from ia import runner
from ia.api.app import create_app
from ia.core.db import session_scope
from ia.core.models import Outreach
from ia.outreach import manual, queue, send

from .test_outreach import drafted, env  # noqa: F401  (fixture)
from .test_targets import tcfg  # noqa: F401  (fixture)

JSON = {"Content-Type": "application/json"}


def client(env, gm):  # noqa: F811
    return TestClient(create_app(env, gmail_factory=lambda http: gm), base_url="http://127.0.0.1:8000")


def test_manual_log_counts_email_toward_cap_only(env):  # noqa: F811
    today = queue.local_day_start(env).date()
    with session_scope(env) as s:
        before = queue.sent_today(s, env)
        manual.log(s, company="Acme", person="Pat", channel="linkedin", happened_on=today)
        assert queue.sent_today(s, env) == before  # LinkedIn: not an email
        m = manual.log(s, company="acme", person="Pat", channel="email", happened_on=today)
        assert m.company_id == "acme"  # matched to the known company
        assert queue.sent_today(s, env) == before + 1
        manual.log(s, company="Acme", person="Pat", channel="email",
                   happened_on=today - timedelta(days=1))  # fmt: skip
        assert queue.sent_today(s, env) == before + 1  # yesterday's does not count today
        with pytest.raises(manual.ManualError):
            manual.log(s, company="Acme", person="Pat", channel="fax", happened_on=today)
        with pytest.raises(manual.ManualError):
            manual.log(s, company="Acme", person="", channel="x", happened_on=today)


def test_duplicate_warning_across_channels(env):  # noqa: F811
    gm, o1, o2 = drafted(env)  # o1 at acme, o2 at delta
    with session_scope(env) as s:
        assert manual.recent_contacts(s, "acme", "Acme", exclude=o1) == []
        manual.log(s, company="Acme", person="Sam Roe", channel="linkedin",
                   happened_on=date.today())  # fmt: skip
    c = client(env, gm)
    rows = {r["id"]: r for r in c.get("/today").json()["awaiting_approval"]}
    assert any("LinkedIn to Sam Roe" in w for w in rows[o1]["dup_warnings"])
    assert rows[o2]["dup_warnings"] == []  # other company
    # an approved email warns the other drafts of the same company too
    with session_scope(env) as s:
        old = datetime.now(UTC) - timedelta(days=10)
        manual.log(s, company="Delta", person="Old", channel="x", happened_on=old.date())
        assert manual.recent_contacts(s, "delta", "Delta", exclude=o2) == []  # > 7 days ago
    send.approve(env, gm, o1, send.review(env, gm, o1).live_hash, via="test")
    with session_scope(env) as s:
        assert any("approved and about to go" in w
                   for w in manual.recent_contacts(s, "acme", "Acme"))  # fmt: skip


def test_skip_reason_outcome_preview_and_timeline(env):  # noqa: F811
    gm, o1, o2 = drafted(env)
    c = client(env, gm)
    r = c.post(f"/outreach/{o2}/cancel", headers=JSON, json={"skip_reason": "too_big"})
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    assert r.json()["skip_reason"] == "too_big"
    bad = c.post(f"/outreach/{o1}/cancel", headers=JSON, json={"skip_reason": "bored"})
    assert bad.status_code == 422  # only the five reasons

    d = c.get(f"/outreach/{o1}").json()["draft"]
    sents = [{k: v for k, v in x.items() if k != "claims"} for x in d["sentences"]]
    p = c.post(f"/outreach/{o1}/preview", headers=JSON,
               json={"subject": d["subject"], "sentences": sents}).json()  # fmt: skip
    assert p["errors"] == [] and p["body"].startswith("Hi ") and p["words"] > 5
    sents[0] = {**sents[0], "text": sents[0]["text"] + " I scored 99% on everything."}
    p2 = c.post(f"/outreach/{o1}/preview", headers=JSON,
                json={"subject": d["subject"], "sentences": sents}).json()  # fmt: skip
    assert p2["errors"]  # an invented number is caught while typing
    assert c.get(f"/outreach/{o1}").json()["draft"]["version"] == d["version"]  # nothing saved

    # reply outcome tags
    r = c.post(f"/outreach/{o1}/outcome", headers=JSON, json={"outcome": "interested"})
    assert r.json()["reply_outcome"] == "interested"
    assert c.post(f"/outreach/{o1}/outcome", headers=JSON,
                  json={"outcome": "maybe"}).status_code == 422  # fmt: skip

    m = c.post("/manual", headers=JSON, json={"company": "Acme", "person": "Sam", "channel": "x",
                                              "happened_on": str(date.today()),
                                              "note": "asked about interns"}).json()  # fmt: skip
    assert m["company_id"] == "acme" and m["dup_warnings"] == []
    assert c.post(f"/manual/{m['id']}/outcome", headers=JSON,
                  json={"outcome": "not_now"}).json()["outcome"] == "not_now"  # fmt: skip
    tl = c.get("/companies/acme/timeline").json()
    assert {(i["source"], i["channel"]) for i in tl} == {("tool", "email"), ("manual", "x")}
    assert c.get("/today").json()["manual_recent"][0]["person"] == "Sam"


def test_followups_due_lists_sent_without_reply(env):  # noqa: F811
    gm, o1, _ = drafted(env)
    send.approve_and_send(env, gm, o1, send.review(env, gm, o1).live_hash)
    with session_scope(env) as s:
        s.get(Outreach, o1).sent_at = datetime.now(UTC) - timedelta(days=9)
        d = manual.followups_due(s, env)
        assert [(x.outreach_id, x.days, x.due) for x in d] == [(o1, 9, True)]
    row = client(env, gm).get("/today").json()["followups_due"][0]
    assert row["row"]["id"] == o1 and row["due"] and row["days"] == 9 and row["due_in"] == 0
    assert row["row"]["thread_url"].startswith("https://mail.google.com/mail/")
    assert "#all/" in row["row"]["thread_url"]


def test_reconnect_gmail_starts_the_auth_command(env, monkeypatch):  # noqa: F811
    calls = []
    monkeypatch.setattr(runner, "_spawn", lambda cfg, name, args, cwd: calls.append(args) or 4242)
    r = client(env, None).post("/gmail/reconnect", headers=JSON, json={}).json()
    assert r["ok"] and r["details"]["pid"] == 4242
    assert calls[0][-3:] == ["ia", "gmail", "auth"]


def test_logged_today_counts_before_utc_midnight(env):  # noqa: F811
    # 00:30 IST on 14 Dec is 19:00 UTC on 13 Dec: an entry for the local date must still warn
    now = datetime(2026, 12, 13, 19, 0, tzinfo=UTC)
    local = date(2026, 12, 14)
    with session_scope(env) as s:
        manual.log(s, company="Acme", person="Sam", channel="linkedin", happened_on=local)
        assert manual.recent_contacts(s, "acme", "Acme", now=now) == []  # UTC date: skipped
        assert manual.recent_contacts(s, "acme", "Acme", now=now, today=local)
