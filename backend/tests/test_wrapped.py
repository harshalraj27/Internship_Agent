"""Dashboard step 9: weekly Wrapped. Same counting rules as Results, and the sample-size guard
(no reply rate with fewer than MIN_REPLIES replies or MIN_BASE delivered contacts).
SYNTHETIC data and a fake Gmail; nothing is sent."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from ia.api.app import create_app
from ia.core.config import REPO_ROOT
from ia.core.db import session_scope
from ia.core.models import ManualOutreach, Outreach
from ia.outreach import activity, manual, results, wrapped

from .test_outreach import drafted, env  # noqa: F401  (fixture)
from .test_targets import tcfg  # noqa: F401  (fixture)

# A fixed Wednesday noon (UTC and IST give the same date), so the week is Mon 7 - Sun 13.
NOW = datetime(2026, 12, 9, 6, 30, tzinfo=UTC)
TODAY = NOW.date()
MON = TODAY - timedelta(days=2)


def test_zero_replies_is_not_enough_data(env):  # noqa: F811
    _gm, o1, _o2 = drafted(env)
    with session_scope(env) as s:
        o = s.get(Outreach, o1)
        o.status, o.sent_at = "SENT", NOW - timedelta(hours=1)
        manual.log(s, company="Beta", person="Pat", channel="linkedin", happened_on=TODAY)
        manual.log(s, company="Gamma", person="Old", channel="x",
                   happened_on=MON - timedelta(days=3))  # last week  # fmt: skip
    with session_scope(env) as s:
        w = wrapped.compute(s, env, now=NOW)
        r = results.compute(s, now=NOW, today=TODAY, weeks=2)
    assert (w.start, w.end, w.is_current) == (MON, MON + timedelta(days=6), True)
    assert w.contacted == r.weeks[1].counts == {"email": 1, "linkedin": 1, "x": 0}
    assert w.prev_contacted == {"email": 0, "linkedin": 0, "x": 1}
    assert w.companies == ["Acme", "Beta"] and w.companies_total == 2
    assert w.total_replies == 0 and w.enough is False
    assert all(x.rate is None for x in w.rates)
    assert [d.day for d in w.days][0] == MON and len(w.days) == 7
    assert all(d.total == 0 for d in w.days if d.day > TODAY)  # nothing in the future


def test_rates_need_enough_replies_and_contacts(env):  # noqa: F811
    with session_scope(env) as s:
        for i in range(12):
            manual.log(s, company=f"Co{i}", person="P", channel="linkedin",
                       happened_on=MON - timedelta(days=10))  # fmt: skip
        for i in range(4):
            manual.log(s, company=f"X{i}", person="P", channel="x", happened_on=MON)
        s.flush()
        ms = s.query(ManualOutreach).filter_by(channel="linkedin").limit(2).all()
        for m in ms:
            m.outcome, m.outcome_at = "interested", NOW - timedelta(days=1)
    with session_scope(env) as s:
        w = wrapped.compute(s, env, now=NOW)
    assert w.total_replies == 2 and not w.enough  # 2 < MIN_REPLIES
    assert w.replies == 2  # counted in the week they arrived
    with session_scope(env) as s:
        m = s.query(ManualOutreach).filter_by(channel="x").first()
        m.outcome, m.outcome_at = "call", NOW
    with session_scope(env) as s:
        w = wrapped.compute(s, env, now=NOW)
    rate = {x.channel: x for x in w.rates}
    assert w.enough and rate["linkedin"].base == 12 and rate["linkedin"].rate == round(2 / 12, 3)
    assert rate["x"].rate is None  # only 4 contacts: below MIN_BASE
    assert rate["email"].rate is None


def test_wrapped_api(env):  # noqa: F811
    shutil.copy(REPO_ROOT / "config" / "discovery.yaml", env.config_dir / "discovery.yaml")
    c = TestClient(create_app(env), base_url="http://127.0.0.1:8000")
    today = datetime.now(activity.tz(env)).date()
    w = c.get("/wrapped").json()
    assert w["is_current"] and w["start"] == wrapped.week_start(today).isoformat()
    assert w["min_replies"] == wrapped.MIN_REPLIES and len(w["days"]) == 7
    last = c.get(f"/wrapped?week={(today - timedelta(days=7)).isoformat()}").json()
    assert last["is_current"] is False and last["end"] < w["start"]
    future = c.get(f"/wrapped?week={(today + timedelta(days=30)).isoformat()}").json()
    assert future["start"] == w["start"]  # clamped to this week
