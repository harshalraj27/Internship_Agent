"""Results by channel (dashboard step 3): how many people were contacted by email, LinkedIn and
X, how many replied, and how long a reply took. Read-only; computed from what is stored.

Counting rules (decision 027):
- One row per first contact. A follow-up is part of the same conversation: a reply to it counts
  as a reply to the first email, and it is not counted as a second contact.
- Tool emails and DMs count once they were sent. Bounced emails are shown but left out of the
  reply rate, since nobody received them.
- Manual entries count from the day you logged them. A reply is any outcome other than
  "no reply". Their time to reply is measured to when you tagged the outcome, so it is an upper
  bound and marked as approximate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.models import ManualOutreach, Outreach, utcnow
from ia.outreach.queue import SENT_LIKE, as_utc

CHANNELS = ("email", "linkedin", "x")


@dataclass
class Channel:
    channel: str
    contacted: int = 0
    bounced: int = 0
    replied: int = 0
    tool: int = 0
    manual: int = 0
    days: list[float] = field(default_factory=list)
    approx: int = 0  # replies whose time is measured to the outcome tag (manual entries)
    outcomes: dict[str, int] = field(default_factory=dict)

    @property
    def rate(self) -> float | None:
        base = self.contacted - self.bounced
        return round(self.replied / base, 3) if base > 0 else None

    @property
    def median_days(self) -> float | None:
        return round(median(self.days), 1) if self.days else None


@dataclass
class Week:
    start: date
    counts: dict[str, int]
    replies: int = 0


@dataclass
class Results:
    channels: list[Channel]
    weeks: list[Week]


def _week(d: date) -> date:
    return d - timedelta(days=d.weekday())


def compute(session: Session, *, now: datetime | None = None, today: date | None = None,
            weeks: int = 12) -> Results:  # fmt: skip
    """`today` is the owner's local date (manual entries carry local dates)."""
    now = as_utc(now or utcnow())
    today = today or now.date()
    ch = {c: Channel(c) for c in CHANNELS}
    first = today - timedelta(weeks=weeks - 1)
    wk = {_week(first) + timedelta(weeks=i): Week(_week(first) + timedelta(weeks=i),
                                                  dict.fromkeys(CHANNELS, 0))
          for i in range(weeks)}  # fmt: skip

    def bump(when: date, channel: str, replied_on: date | None) -> None:
        w = wk.get(_week(when))
        if w:
            w.counts[channel] += 1
        r = wk.get(_week(replied_on)) if replied_on else None
        if r:
            r.replies += 1

    rows = session.scalars(select(Outreach).where(Outreach.sent_at.is_not(None))).all()
    replies: dict[int, datetime] = {}  # first outreach id -> earliest reply in its conversation
    for o in rows:
        if o.replied_at is None:
            continue
        root = o.parent_id if o.kind == "followup" and o.parent_id else o.id
        at = as_utc(o.replied_at)
        replies[root] = min(at, replies.get(root, at))
    for o in rows:
        if o.kind == "followup" or o.status not in SENT_LIKE:
            continue
        c = ch["x" if o.kind == "x_dm" else "email"]
        c.contacted, c.tool = c.contacted + 1, c.tool + 1
        if o.status == "BOUNCED":
            c.bounced += 1
        sent = as_utc(o.sent_at)  # type: ignore[arg-type]
        got = replies.get(o.id)
        if got is not None:
            c.replied += 1
            c.days.append(max(0.0, (got - sent).total_seconds() / 86400))
        if o.reply_outcome:
            c.outcomes[o.reply_outcome] = c.outcomes.get(o.reply_outcome, 0) + 1
        bump(sent.date(), c.channel, got.date() if got else None)

    manual = select(ManualOutreach).where(ManualOutreach.happened_on <= today)
    for m in session.scalars(manual):
        c = ch[m.channel]
        c.contacted, c.manual = c.contacted + 1, c.manual + 1
        replied = m.outcome is not None and m.outcome != "no_reply"
        tagged = as_utc(m.outcome_at).date() if m.outcome_at else None
        if m.outcome:
            c.outcomes[m.outcome] = c.outcomes.get(m.outcome, 0) + 1
        if replied:
            c.replied += 1
            if tagged:
                c.days.append(float(max(0, (tagged - m.happened_on).days)))
                c.approx += 1
        bump(m.happened_on, m.channel, tagged if replied else None)

    return Results(channels=list(ch.values()), weeks=sorted(wk.values(), key=lambda w: w.start))
