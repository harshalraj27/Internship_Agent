"""Dashboard step 10: snooze (decision 028, D4). `ia daily` and "Needs a contact" skip a snoozed
company; with pause_followups, due follow-ups wait (not cancelled) until the snooze ends.
SYNTHETIC data; nothing is fetched or sent."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from ia.api.app import create_app
from ia.core.config import REPO_ROOT
from ia.core.db import session_scope
from ia.core.models import Outreach
from ia.discovery import daily, needs_contact, snooze
from ia.discovery import settings as dsettings
from ia.outreach import manual, queue, sync

from .test_contact_sources import company, contact, dcfg  # noqa: F401  (fixture)
from .test_outreach import drafted, env  # noqa: F401  (fixture)
from .test_targets import tcfg  # noqa: F401  (fixture)

JSON = {"Content-Type": "application/json"}


def test_snooze_api_rules(env):  # noqa: F811
    shutil.copy(REPO_ROOT / "config" / "discovery.yaml", env.config_dir / "discovery.yaml")
    c = TestClient(create_app(env), base_url="http://127.0.0.1:8000")
    today = queue.local_day_start(env).date()
    soon = (today + timedelta(days=14)).isoformat()
    bad = [({"until": today.isoformat(), "reason": "r"}, 422),
           ({"until": soon, "reason": "  "}, 422),
           ({"until": (today + timedelta(days=400)).isoformat(), "reason": "r"}, 422)]
    for body, code in bad:
        assert c.post("/companies/delta/snooze", json=body, headers=JSON).status_code == code
    assert c.post("/companies/nope/snooze", json={"until": soon, "reason": "r"},
                  headers=JSON).status_code == 404  # fmt: skip
    f = c.post("/companies/delta/snooze", json={"until": soon, "reason": "after exams",
                                                "pause_followups": True}, headers=JSON).json()
    assert f["snoozed_until"] == soon and f["snooze_followups"]
    assert f["snooze_reason"] == "after exams"
    assert c.get("/map").json()["excluded"]["snoozed"] == 1
    f = c.post("/companies/delta/unsnooze", json={}, headers=JSON).json()
    assert f["snoozed_until"] is None and f["snooze_followups"] is False


def test_daily_and_needs_contact_skip_snoozed(dcfg, session):  # noqa: F811
    st = dsettings.load(dcfg)
    a = company(session, dcfg, "Alpha", score=90)
    b = company(session, dcfg, "Bravo", score=80)
    contact(session, a, "a@alpha.example", 10)
    lonely = company(session, dcfg, "Lonely", score=70)
    today = queue.local_day_start(dcfg).date()
    snooze.snooze(session, a, until=today + timedelta(days=3), reason="t", today=today)
    snooze.snooze(session, lonely, until=today + timedelta(days=3), reason="t", today=today)
    r = daily.queue_targets(session, dcfg, 55, min_skills=2, settings=st, dry_run=True)
    assert a not in [x["company"] for x in r["candidates"]]
    assert lonely not in [x["company"] for x in needs_contact.top(session, dcfg, st)]
    assert b in [x["company"] for x in needs_contact.top(session, dcfg, st)]
    snooze.wake(session, a)
    r = daily.queue_targets(session, dcfg, 55, min_skills=2, settings=st, dry_run=True)
    assert a in [x["company"] for x in r["candidates"]]


def test_paused_followups_wait_until_the_snooze_ends(env):  # noqa: F811
    _gm, o1, _o2 = drafted(env)
    now = datetime.now(UTC)
    today = queue.local_day_start(env, now).date()
    with session_scope(env) as s:
        o = s.get(Outreach, o1)
        o.status, o.sent_at = "SENT", now - timedelta(days=env.outreach.followup_after_days + 1)
        cid = o.company_id
        snooze.snooze(s, cid, until=today + timedelta(days=5), reason="t", today=today,
                      pause_followups=True)  # fmt: skip
    with session_scope(env) as s:
        rep = sync.SyncReport()
        sync._followups(s, env, now, rep)
        assert rep.followups_queued == [] and rep.followups_cancelled == []
        d = next(x for x in manual.followups_due(s, env, now) if x.outreach_id == o1)
        assert d.due is False and d.due_in == 6  # the day after the snooze ends
        st = snooze.active(s, today)[cid]
        st.snooze_followups = False  # snoozed, but follow-ups not paused
    with session_scope(env) as s:
        rep = sync.SyncReport()
        sync._followups(s, env, now, rep)
        assert len(rep.followups_queued) == 1
