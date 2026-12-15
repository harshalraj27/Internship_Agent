"""Snooze (decision 028, D4): hide a company until a date. While snoozed, `ia daily` does not
queue it and it is left out of the map and "Needs a contact". With `pause_followups`, due
follow-ups to it are not queued until the snooze ends (follow-ups already queued or drafted stay
in the review queue; nothing is ever sent without your approval). Stored in company_state.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.models import Company, CompanyState, utcnow

MAX_DAYS = 365


class SnoozeError(ValueError):
    pass


def active(session: Session, today: date) -> dict[str, CompanyState]:
    """company id -> its state, for companies snoozed through `today` or later."""
    q = select(CompanyState).where(CompanyState.snoozed_until.is_not(None),
                                   CompanyState.snoozed_until >= today)  # fmt: skip
    return {s.company_id: s for s in session.scalars(q)}


def ids(session: Session, today: date) -> set[str]:
    return {cid.lower() for cid in active(session, today)}


def pauses_followups(session: Session, company_id: str | None, today: date) -> date | None:
    """The snooze end date when follow-ups to this company are paused, else None."""
    if not company_id:
        return None
    st = session.get(CompanyState, company_id)
    if st and st.snooze_followups and st.snoozed_until and st.snoozed_until >= today:
        return st.snoozed_until
    return None


def snooze(session: Session, company_id: str, *, until: date, reason: str, today: date,
           pause_followups: bool = False) -> CompanyState:  # fmt: skip
    if session.get(Company, company_id) is None:
        raise SnoozeError(f"no company {company_id}")
    if not reason.strip():
        raise SnoozeError("give a reason (kept in the audit log)")
    if until <= today:
        raise SnoozeError("pick a date after today")
    if until > today + timedelta(days=MAX_DAYS):
        raise SnoozeError(f"at most {MAX_DAYS} days ahead")
    st = session.get(CompanyState, company_id) or CompanyState(company_id=company_id)
    st.snoozed_until, st.snooze_followups = until, pause_followups
    st.snooze_reason, st.updated_at = reason.strip(), utcnow()
    session.add(st)
    audit.record(session, actor="owner", action="company_snooze", entity_type="company",
                 entity_id=company_id, after=until.isoformat(),
                 details={"reason": reason.strip(),
                          "pause_followups": pause_followups})  # fmt: skip
    return st


def wake(session: Session, company_id: str) -> None:
    st = session.get(CompanyState, company_id)
    if st is None or st.snoozed_until is None:
        return
    before = st.snoozed_until.isoformat()
    st.snoozed_until, st.snooze_followups, st.snooze_reason = None, False, None
    st.updated_at = utcnow()
    audit.record(session, actor="owner", action="company_unsnooze", entity_type="company",
                 entity_id=company_id, before=before)  # fmt: skip
