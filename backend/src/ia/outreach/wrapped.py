"""Weekly Wrapped (dashboard step 9): one week of outreach at a glance. Read-only.

Counts use the Results rules (decision 027) by calling `results.compute`: one row per first
contact, follow-ups belong to the first email's conversation, replies are counted in the week
they arrived, bounced emails are left out of the reply rate, manual entries count from the day
you logged them. Weeks start on Monday, like Results.

Sample-size guard: a reply rate from a handful of contacts is noise. No rate is shown until
there are at least MIN_REPLIES replies in total, and a channel's rate only once it has
MIN_BASE delivered contacts (contacted minus bounced). Below that it says "not enough data".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import ManualOutreach, Outreach
from ia.outreach import activity, results
from ia.outreach.queue import SENT_LIKE, as_utc

MIN_REPLIES = 3
MIN_BASE = 10
COMPANIES_SHOWN = 12


@dataclass
class Rate:
    channel: str
    base: int  # contacted minus bounced, all time
    replied: int
    rate: float | None  # None when base < MIN_BASE or total replies < MIN_REPLIES


@dataclass
class Wrapped:
    start: date
    end: date
    is_current: bool
    contacted: dict[str, int]
    prev_contacted: dict[str, int]
    replies: int
    prev_replies: int
    approved: int
    followups: int
    days: list[activity.Day]
    companies: list[str]
    companies_total: int
    streak: int
    longest: int
    total_replies: int  # all time
    enough: bool  # total_replies >= MIN_REPLIES
    rates: list[Rate] = field(default_factory=list)


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def compute(session: Session, cfg: Config, *, day: date | None = None,
            now: datetime | None = None) -> Wrapped:  # fmt: skip
    """The week that contains `day` (default: this week, in the owner's time zone)."""
    zone = activity.tz(cfg)
    today = (now.astimezone(zone) if now else datetime.now(zone)).date()
    start = week_start(min(day or today, today))
    end = start + timedelta(days=6)
    last = min(end, today)

    # Same rules as Results: two weeks ending with this one, and all-time channel totals.
    r = results.compute(session, now=now, today=last, weeks=2)
    prev, this = r.weeks[0], r.weeks[1]
    assert this.start == start, (this.start, start)
    total = results.compute(session, now=now, today=today, weeks=1)

    days = activity.days(session, cfg, today=end, n=7)
    days = [d if d.day <= today else activity.Day(d.day) for d in days]  # nothing in the future
    cur, longest, _ = activity.streak(activity.days(session, cfg, today=today, n=371))

    names: list[str] = []
    first = select(Outreach).where(Outreach.sent_at.is_not(None), Outreach.kind != "followup",
                                   Outreach.status.in_(SENT_LIKE))  # fmt: skip
    followups = 0
    for o in session.scalars(select(Outreach).where(Outreach.sent_at.is_not(None))):
        sent = as_utc(o.sent_at).date()  # type: ignore[arg-type]  # Results uses the UTC date
        if start <= sent <= end and o.kind == "followup" and o.status in SENT_LIKE:
            followups += 1
    for o in session.scalars(first):
        if start <= as_utc(o.sent_at).date() <= end:  # type: ignore[arg-type]
            names.append(o.company_name)
    for m in session.scalars(select(ManualOutreach).where(
            ManualOutreach.happened_on >= start, ManualOutreach.happened_on <= last)):  # fmt: skip
        names.append(m.company_name)
    unique = sorted(set(names), key=str.lower)

    replied_all = sum(c.replied for c in total.channels)
    enough = replied_all >= MIN_REPLIES
    rates = []
    for c in total.channels:
        base = c.contacted - c.bounced
        ok = enough and base >= MIN_BASE
        rates.append(Rate(c.channel, base, c.replied, c.rate if ok else None))

    return Wrapped(
        start=start, end=end, is_current=start == week_start(today),
        contacted=this.counts, prev_contacted=prev.counts,
        replies=this.replies, prev_replies=prev.replies,
        approved=sum(d.approved for d in days), followups=followups, days=days,
        companies=unique[:COMPANIES_SHOWN], companies_total=len(unique),
        streak=cur, longest=longest, total_replies=replied_all, enough=enough, rates=rates,
    )  # fmt: skip
