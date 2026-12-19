"""Queueing outreach, and the sending rules that apply before anything is composed:

- the contact must be active and have an email;
- one email per (job, contact, kind); for speculative emails one per (company, contact);
- no second email to the same contact within `cooldown_days` (7) unless the owner gives a
  typed override reason (audited). Follow-ups are exempt: they are the planned second email;
- the daily cap (5, all kinds) is enforced at send time (send.py), when it matters.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ia.core import audit, states
from ia.core.config import Config
from ia.core.models import (
    Contact,
    MatchAssessment,
    Opportunity,
    Outreach,
    ResumeVariant,
    utcnow,
)
from ia.outreach import contacts

JOB_KINDS = ("cold", "referral", "application")
KINDS = (*JOB_KINDS, "speculative", "x_dm")  # x_dm: drafted here, sent by the owner in X
LIVE = ("QUEUED", "AWAITING_AI", "READY", "DRAFTED", "APPROVED", "NEEDS_HUMAN_EDIT", "SENDING")
SENT_LIKE = ("SENT", "REPLIED", "BOUNCED", "NEEDS_MANUAL_CHECK")


class QueueError(Exception):
    pass


def as_utc(d: datetime) -> datetime:
    """SQLite returns naive datetimes; everything stored is UTC."""
    from datetime import UTC

    return d if d.tzinfo else d.replace(tzinfo=UTC)


def last_sent_to(session: Session, contact_id: int) -> datetime | None:
    d = session.scalar(
        select(func.max(Outreach.sent_at)).where(
            Outreach.contact_id == contact_id, Outreach.sent_at.is_not(None)
        )
    )
    return as_utc(d) if d else None


def in_cooldown(session: Session, cfg: Config, contact_id: int, now: datetime | None = None) -> (
    datetime | None
):  # fmt: skip
    """The last send to this contact if it is within the cool-down, else None."""
    last = last_sent_to(session, contact_id)
    now = now or utcnow()
    if last and now - last < timedelta(days=cfg.outreach.cooldown_days):
        return last
    return None


def local_day_start(cfg: Config, now: datetime | None = None) -> datetime:
    tz = ZoneInfo(cfg.outreach.timezone)
    local = (now or utcnow()).astimezone(tz)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def sent_today(session: Session, cfg: Config, now: datetime | None = None) -> int:
    """Send attempts since local midnight (SENDING counts: it may have gone out), plus emails the
    owner logged as sent by hand today (manual outreach, channel email; decision 026)."""
    from ia.core.models import ManualOutreach

    start = local_day_start(cfg, now)
    rows = session.scalars(
        select(Outreach.send_attempted_at).where(Outreach.send_attempted_at.is_not(None))
    )
    tool = sum(1 for d in rows if as_utc(d) >= start)
    by_hand = session.scalars(select(ManualOutreach.id).where(
        ManualOutreach.channel == "email", ManualOutreach.happened_on == start.date()))  # fmt: skip
    return tool + len(list(by_hand))


def queue(
    session: Session,
    cfg: Config,
    *,
    contact_id: int,
    kind: str,
    opportunity_id: int | None = None,
    company_id: str | None = None,
    override_reason: str | None = None,
    variant_id: str | None = None,
    actor: str = "owner",  # "system" when `ia daily` queues a target above the fit threshold
) -> Outreach:
    if kind not in KINDS:
        raise QueueError(f"kind must be one of {KINDS}")
    c = session.get(Contact, contact_id)
    if c is None:
        raise QueueError(f"no contact {contact_id}")
    if c.status != "active":
        raise QueueError(f"contact {contact_id} is {c.status}")
    if kind == "x_dm":
        from ia.core.models import XPost

        if session.scalar(select(XPost.id).where(XPost.contact_id == c.id)) is None:
            raise QueueError(f"contact {contact_id} has no pasted X post (ia add-x); no DM")
    elif not c.email:
        raise QueueError(f"contact {contact_id} has no email address; it cannot be emailed")

    opp = None
    if kind in JOB_KINDS:
        if opportunity_id is None:
            raise QueueError(f"{kind} needs a job (opportunity_id)")
        opp = session.get(Opportunity, opportunity_id)
        if opp is None:
            raise QueueError(f"no opportunity {opportunity_id}")
        if opp.status in ("CLOSED", "SKIPPED"):
            raise QueueError(f"opportunity {opportunity_id} is {opp.status}")
        company_id, company_name = opp.company_id, opp.company_name
    else:
        if opportunity_id is not None:
            raise QueueError("speculative emails have no job; leave opportunity_id empty")
        if c.company_id is None:
            contacts.link_company(session, c)  # company may have been added after the contact
        company_id = company_id or c.company_id
        company_name = c.company_name
        if company_id and c.company_id and company_id != c.company_id:
            raise QueueError(f"contact {contact_id} is at {c.company_id}, not {company_id}")

    dup = select(Outreach).where(Outreach.contact_id == c.id, Outreach.kind == kind,
                                 Outreach.parent_id.is_(None))  # fmt: skip
    if opp is not None:
        dup = dup.where(Outreach.opportunity_id == opp.id)
    else:
        dup = dup.where(func.lower(Outreach.company_name) == company_name.lower(),
                        Outreach.opportunity_id.is_(None))  # fmt: skip
    existing = session.scalar(dup)
    if existing is not None:
        raise QueueError(f"already outreach {existing.id} ({existing.status}) of kind {kind} "
                         f"to this contact for this {'job' if opp else 'company'}")  # fmt: skip

    last = in_cooldown(session, cfg, c.id)
    if last and not (override_reason and override_reason.strip()):
        days = cfg.outreach.cooldown_days
        raise QueueError(f"contact {contact_id} was emailed on {last:%Y-%m-%d}; within "
                         f"{days} days you must give an override reason")  # fmt: skip
    pending = session.scalar(
        select(Outreach).where(Outreach.contact_id == c.id, Outreach.status.in_(LIVE))
    )
    if pending is not None and not (override_reason and override_reason.strip()):
        raise QueueError(f"outreach {pending.id} to this contact is still {pending.status}; "
                         "give an override reason to queue another")  # fmt: skip

    variant = None
    if variant_id is not None:  # owner's choice of resume for this email
        if session.get(ResumeVariant, variant_id) is None:
            raise QueueError(f"no resume variant {variant_id!r}")
        variant = variant_id
    elif opp is not None:
        m = session.get(MatchAssessment, opp.id)
        variant = m.variant_id if m else None
    elif kind == "speculative":  # Phase 4: by company tags (outreach/defaults.py)
        from ia.outreach import defaults

        variant = defaults.variant(session, cfg, company_id)
    row = Outreach(kind=kind, opportunity_id=opp.id if opp else None, company_id=company_id,
                   company_name=company_name, contact_id=c.id, status="QUEUED",
                   variant_id=variant, compose_attempts=0,
                   cooldown_override=(override_reason or "").strip() or None)  # fmt: skip
    session.add(row)
    session.flush()
    audit.record(session, actor=actor, action="outreach_queue", entity_type="outreach",
                 entity_id=str(row.id), after="QUEUED",
                 details={"kind": kind, "contact": c.id, "opportunity": row.opportunity_id,
                          "override": row.cooldown_override})  # fmt: skip
    return row


def set_variant(session: Session, outreach_id: int, variant_id: str) -> Outreach:
    """Owner changes the resume of an email that is still waiting to be written."""
    o = session.get(Outreach, outreach_id)
    if o is None:
        raise QueueError(f"no outreach {outreach_id}")
    if o.status not in ("QUEUED", "AWAITING_AI"):  # later, the attachment is already in a draft
        raise QueueError(f"outreach {outreach_id} is {o.status}; the resume can't be changed")
    if o.kind in ("followup", "x_dm"):
        raise QueueError(f"a {o.kind} carries no resume")
    if session.get(ResumeVariant, variant_id) is None:
        raise QueueError(f"no resume variant {variant_id!r}")
    before, o.variant_id, o.updated_at = o.variant_id, variant_id, utcnow()
    audit.record(session, actor="owner", action="outreach_variant", entity_type="outreach",
                 entity_id=str(o.id), before=before, after=variant_id)  # fmt: skip
    return o


def cancel(session: Session, outreach_id: int, reason: str,
           skip_reason: str | None = None) -> Outreach:  # fmt: skip
    """Cancel an unsent email. `skip_reason` (a manual.SKIP_REASONS code) is kept on the row so
    ranking can learn from it later."""
    o = session.get(Outreach, outreach_id)
    if o is None:
        raise QueueError(f"no outreach {outreach_id}")
    try:
        states.transition(session, "outreach", o, str(o.id), "CANCELLED", actor="owner",
                          details={"reason": reason, "skip_reason": skip_reason})  # fmt: skip
    except states.InvalidTransition as e:
        raise QueueError(str(e)) from None
    o.skip_reason = skip_reason
    o.updated_at = utcnow()
    return o
