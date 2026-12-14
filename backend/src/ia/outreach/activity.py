"""Outreach activity per day, for Today's heatmap and streak (dashboard step 7).

Counts things the owner did, by local date (cfg.outreach.timezone, the same day the daily cap uses):
  approved  emails approved (one per approval row; an Undo then re-approve counts twice)
  sent      emails that went out (Outreach.sent_at, every kind except x_dm)
  dms       X DMs marked sent (x_dm outreach with sent_at)
  manual    outreach logged by hand (ManualOutreach.happened_on)
Pure reads; nothing here changes the database.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import Approval, ManualOutreach, Outreach
from ia.outreach import queue

KINDS = ("approved", "sent", "dms", "manual")


@dataclass
class Day:
    day: date
    approved: int = 0
    sent: int = 0
    dms: int = 0
    manual: int = 0

    @property
    def total(self) -> int:
        return self.approved + self.sent + self.dms + self.manual


def tz(cfg: Config) -> tzinfo:
    return ZoneInfo(cfg.outreach.timezone)


def local_day(at: datetime, zone: tzinfo) -> date:
    return queue.as_utc(at).astimezone(zone).date()


def days(session: Session, cfg: Config, *, today: date, n: int) -> list[Day]:
    """The last `n` local days ending `today`, oldest first, zeros included."""
    zone = tz(cfg)
    first = today - timedelta(days=n - 1)
    out = {first + timedelta(days=i): Day(first + timedelta(days=i)) for i in range(n)}

    def add(d: date, kind: str) -> None:
        if d in out:
            setattr(out[d], kind, getattr(out[d], kind) + 1)

    # A day of slack so an early-morning local time is not cut off by the UTC filter.
    since = datetime.combine(first - timedelta(days=1), datetime.min.time(), tzinfo=UTC)
    for (at,) in session.execute(select(Approval.approved_at).where(Approval.approved_at >= since)):
        add(local_day(at, zone), "approved")
    for kind, at in session.execute(
        select(Outreach.kind, Outreach.sent_at).where(Outreach.sent_at.is_not(None),
                                                      Outreach.sent_at >= since)):  # fmt: skip
        add(local_day(at, zone), "dms" if kind == "x_dm" else "sent")
    for (d,) in session.execute(
        select(ManualOutreach.happened_on).where(ManualOutreach.happened_on >= first)
    ):
        add(d, "manual")
    return [out[k] for k in sorted(out)]


def streak(rows: list[Day]) -> tuple[int, int, bool]:
    """(current, longest, active_today) over `rows` (oldest first, last = today).
    A streak is unbroken days with any activity. Today with nothing yet does not break it:
    the current streak then ends yesterday."""
    longest = run = 0
    for r in rows:
        run = run + 1 if r.total else 0
        longest = max(longest, run)
    active = bool(rows) and rows[-1].total > 0
    current = 0
    for r in reversed(rows if active else rows[:-1]):
        if not r.total:
            break
        current += 1
    return current, longest, active
