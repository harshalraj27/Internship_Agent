"""Outreach the owner did by hand, skip reasons, reply outcomes, the cross-channel duplicate
warning and the follow-ups-due list (dashboard step 2, decision 026).

Nothing here sends anything or contacts anyone: it records what the owner says they did.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.config import Config
from ia.core.models import Contact, ManualOutreach, Outreach, utcnow
from ia.discovery import snooze
from ia.outreach import contacts
from ia.outreach.queue import as_utc, local_day_start

CHANNELS = ("linkedin", "x", "email")
SKIP_REASONS = ("wrong_domain", "weak_contact", "too_big", "contacted_elsewhere", "other")
OUTCOMES = ("interested", "call", "referred", "not_now", "rejected", "no_reply")
DUP_DAYS = 7
# A contact "happened" once it was sent, or is about to be (approved / sending).
_GONE = ("SENT", "REPLIED", "BOUNCED", "NEEDS_MANUAL_CHECK")
_ABOUT_TO = ("APPROVED", "SENDING")


class ManualError(ValueError):
    pass


def log(session: Session, *, company: str, person: str, channel: str, happened_on: date,
        note: str | None = None) -> ManualOutreach:  # fmt: skip
    if channel not in CHANNELS:
        raise ManualError(f"channel must be one of {CHANNELS}")
    if not company.strip() or not person.strip():
        raise ManualError("company and person are required")
    if happened_on > date.today() + timedelta(days=1):
        raise ManualError("that date is in the future")
    c = contacts.match_company(session, company.strip())
    m = ManualOutreach(company_id=c.id if c else None,
                       company_name=c.name if c else company.strip(),
                       person=person.strip(), channel=channel, happened_on=happened_on,
                       note=(note or "").strip() or None)  # fmt: skip
    session.add(m)
    session.flush()
    audit.record(session, actor="owner", action="manual_outreach", entity_type="manual_outreach",
                 entity_id=str(m.id),
                 details={"company": m.company_name, "channel": channel})  # fmt: skip
    return m


def set_manual_outcome(session: Session, mid: int, outcome: str | None) -> ManualOutreach:
    m = session.get(ManualOutreach, mid)
    if m is None:
        raise ManualError(f"no manual outreach {mid}")
    if outcome is not None and outcome not in OUTCOMES:
        raise ManualError(f"outcome must be one of {OUTCOMES}")
    m.outcome, m.outcome_at = outcome, (utcnow() if outcome else None)
    return m


def set_reply_outcome(session: Session, oid: int, outcome: str | None) -> Outreach:
    o = session.get(Outreach, oid)
    if o is None:
        raise ManualError(f"no outreach {oid}")
    if outcome is not None and outcome not in OUTCOMES:
        raise ManualError(f"outcome must be one of {OUTCOMES}")
    o.reply_outcome = outcome
    audit.record(session, actor="owner", action="reply_outcome", entity_type="outreach",
                 entity_id=str(oid), details={"outcome": outcome})  # fmt: skip
    return o


def recent_contacts(session: Session, company_id: str | None, company_name: str, *,
                    exclude: int | None = None, exclude_manual: int | None = None,
                    now: datetime | None = None, today: date | None = None,
                    days: int = DUP_DAYS) -> list[str]:  # fmt: skip
    """Every contact with this company in the last `days` days, on any channel (email sent or
    approved, X DM, manual LinkedIn/X/email). Used to warn before approving or queueing.
    `today` is the owner's local date (manual entries carry local dates); default: UTC date."""
    now = now or utcnow()
    today = today or now.date()
    since = now - timedelta(days=days)
    cid, name = company_id, company_name.strip()
    out: list[str] = []
    q = select(Outreach).where(Outreach.status.in_(_GONE + _ABOUT_TO))
    q = q.where(or_(Outreach.company_id == cid, Outreach.company_name.ilike(name))
                if cid else Outreach.company_name.ilike(name))  # fmt: skip
    for o in session.scalars(q):
        if o.id == exclude:
            continue
        who = (c.name if (c := session.get(Contact, o.contact_id)) else "?")
        channel = "X DM" if o.kind == "x_dm" else "email"
        if o.status in _ABOUT_TO:
            out.append(f"{channel} to {who} is approved and about to go (#{o.id})")
        elif o.sent_at and as_utc(o.sent_at) >= since:
            out.append(f"{channel} to {who} sent {as_utc(o.sent_at):%d %b} (#{o.id})")
    mq = select(ManualOutreach).where(ManualOutreach.happened_on >= since.date())
    mq = mq.where(or_(ManualOutreach.company_id == cid, ManualOutreach.company_name.ilike(name))
                  if cid else ManualOutreach.company_name.ilike(name))  # fmt: skip
    label = {"linkedin": "LinkedIn", "x": "X", "email": "email (by hand)"}
    for m in session.scalars(mq):
        if m.id == exclude_manual or m.happened_on > today:
            continue
        out.append(f"{label[m.channel]} to {m.person} on {m.happened_on:%d %b} (logged)")
    return out


@dataclass
class Due:
    outreach_id: int
    days: int
    due: bool
    followup_id: int | None
    followup_status: str | None
    due_in: int = 0  # days until the follow-up is due (0 once due)


def followups_due(session: Session, cfg: Config, now: datetime | None = None,
                  limit: int = 40) -> list[Due]:  # fmt: skip
    """Sent emails with no reply, oldest first: days since sent, whether a follow-up is due
    (outreach.followup_after_days) and the follow-up's state if one exists."""
    now = now or utcnow()
    after = cfg.outreach.followup_after_days
    kids = {o.parent_id: o for o in session.scalars(
        select(Outreach).where(Outreach.parent_id.is_not(None)))}  # fmt: skip
    rows = []
    for o in session.scalars(select(Outreach).where(
            Outreach.status == "SENT", Outreach.kind.not_in(("followup", "x_dm")))):  # fmt: skip
        if o.sent_at is None:
            continue
        days = (now - as_utc(o.sent_at)).days
        k = kids.get(o.id)
        due_in = max(0, after - days)
        today = local_day_start(cfg, now).date()
        if (until := snooze.pauses_followups(session, o.company_id, today)) and k is None:
            due_in = max(due_in, (until - today).days + 1)  # paused: due the day after it ends
        rows.append(Due(o.id, days, due_in == 0, k.id if k else None, k.status if k else None,
                        due_in))
    rows.sort(key=lambda r: -r.days)
    return rows[:limit]
