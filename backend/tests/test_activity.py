"""Dashboard step 7: outreach activity per local day, the streak, and the approvals heartbeat.
SYNTHETIC data and a fake Gmail; nothing is sent."""

from __future__ import annotations

import shutil
from datetime import UTC, date, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from ia.api.app import create_app
from ia.core.config import REPO_ROOT
from ia.core.db import session_scope
from ia.core.models import Approval, EmailDraft, Outreach
from ia.outreach import activity, approvals, manual

from .test_outreach import drafted, env  # noqa: F401  (fixture)
from .test_targets import tcfg  # noqa: F401  (fixture)


def D(*totals: int) -> list[activity.Day]:
    start = date(2026, 1, 1)
    return [activity.Day(start + timedelta(days=i), manual=t) for i, t in enumerate(totals)]


def test_streak_rules():
    assert activity.streak(D(1, 1, 0, 1, 1, 1)) == (3, 3, True)
    assert activity.streak(D(1, 1, 1, 0)) == (3, 3, False)  # today empty: streak not broken yet
    assert activity.streak(D(1, 0, 0)) == (0, 1, False)  # yesterday empty: broken
    assert activity.streak(D(0, 0, 0)) == (0, 0, False)
    assert activity.streak([]) == (0, 0, False)


def test_days_count_by_local_date(env):  # noqa: F811
    _gm, o1, o2 = drafted(env)
    zone = activity.tz(env)
    today = datetime.now(zone).date()
    # 00:30 local today is still yesterday in UTC when the zone is ahead of UTC (IST).
    early = datetime.combine(today, datetime.min.time(), tzinfo=zone) + timedelta(minutes=30)
    with session_scope(env) as s:
        d1 = s.scalar(select(EmailDraft).where(EmailDraft.outreach_id == o1))
        s.add(Approval(outreach_id=o1, draft_id=d1.id, content_hash="h" * 64,
                       approved_at=early.astimezone(UTC)))  # fmt: skip
        s.get(Outreach, o1).sent_at = early.astimezone(UTC)
        o = s.get(Outreach, o2)
        o.kind, o.sent_at = "x_dm", datetime.now(UTC) - timedelta(days=2)
        manual.log(s, company="Acme", person="Pat", channel="linkedin", happened_on=today)
        manual.log(s, company="Acme", person="Old", channel="x",
                   happened_on=today - timedelta(days=30))  # outside the window  # fmt: skip
    with session_scope(env) as s:
        rows = activity.days(s, env, today=today, n=7)
    assert [r.day for r in rows][-1] == today and len(rows) == 7
    t = rows[-1]
    assert (t.approved, t.sent, t.dms, t.manual, t.total) == (1, 1, 0, 1, 3)
    assert rows[-3].dms == 1 and sum(r.total for r in rows) == 4


def test_activity_api_and_heartbeat(env):  # noqa: F811
    shutil.copy(REPO_ROOT / "config" / "discovery.yaml", env.config_dir / "discovery.yaml")
    c = TestClient(create_app(env), base_url="http://127.0.0.1:8000")
    a = c.get("/activity?weeks=2").json()
    assert len(a["days"]) == 14 and a["current"] == 0 and a["active_today"] is False
    assert a["timezone"] == env.outreach.timezone
    assert len(c.get("/activity?weeks=999").json()["days"]) == 53 * 7  # clamped

    p = c.get("/today/extra").json()["poller"]
    assert p["at"] is None and p["ok"] is None and p["every_s"] > 0
    when = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
    approvals.write_heartbeat(env, ok=False, error="GmailError", now=when)
    p = c.get("/today/extra").json()["poller"]
    assert p["ok"] is False and p["error"] == "GmailError"
    assert datetime.fromisoformat(p["at"].replace("Z", "+00:00")) == when
    approvals.heartbeat_path(env).write_text("not json", encoding="utf-8")
    assert approvals.read_heartbeat(env) is None  # a damaged file reads as "never ran"
