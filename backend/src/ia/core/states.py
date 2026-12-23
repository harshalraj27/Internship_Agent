"""State machines: one allowed-transition table per entity, one function to move between states.

Nothing else in the code assigns `.status` directly; it calls `transition()`, which
checks the table and writes the audit log. Later phases add their tables here
(opportunity, outreach, approval...).
"""

from __future__ import annotations

from typing import Any, Protocol

from sqlalchemy import inspect, update
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from ia.core import audit

# state -> set of states it may move to
BATCH: dict[str, set[str]] = {
    "EXPORTED": {"IMPORTED", "PARTIAL", "CANCELLED"},
    "PARTIAL": {"IMPORTED", "PARTIAL", "CANCELLED"},  # re-import after fixing rows
    "IMPORTED": set(),
    "CANCELLED": set(),
}

BATCH_ITEM: dict[str, set[str]] = {
    "PENDING": {"VALID", "INVALID"},
    "INVALID": {"VALID", "NEEDS_HUMAN_EDIT"},  # one retry, then a human
    "VALID": set(),
    "NEEDS_HUMAN_EDIT": set(),
}

# Claims: extraction only ever creates PROPOSED. Only an owner action moves a claim to
# CONFIRMED or REJECTED. A changed/removed project marks claims STALE (never deleted).
# An owner edit of a confirmed claim sends it back to PROPOSED for re-confirmation.
CLAIM: dict[str, set[str]] = {
    "PROPOSED": {"CONFIRMED", "REJECTED", "STALE"},
    "CONFIRMED": {"STALE", "REJECTED", "PROPOSED"},
    "STALE": {"CONFIRMED", "REJECTED"},
    "REJECTED": {"PROPOSED"},
}

# Opportunities: NEW on first sight. The owner shortlists or skips. CLOSED when the posting
# disappears from its board (back to NEW if it reappears); owner decisions are kept otherwise.
OPPORTUNITY: dict[str, set[str]] = {
    "NEW": {"SHORTLISTED", "SKIPPED", "CLOSED"},
    "SHORTLISTED": {"SKIPPED", "CLOSED"},
    "SKIPPED": {"SHORTLISTED", "CLOSED"},
    "CLOSED": {"NEW"},
}

# Outreach (Phase 3, decision 015). One email to one contact.
#   QUEUED        created by the owner (or a due follow-up); waits for the next batch export
#   AWAITING_AI   in an exported Claude Code batch (stays here for the one revise round)
#   READY         a draft passed the validator; no Gmail draft yet (Gmail not set up)
#   DRAFTED       the Gmail draft exists and its content hash is stored: Approval queue
#   APPROVED      the owner approved this exact hash (dashboard, bulk, email or CLI); send.send_due
#                 sends it after the undo period, inside the send window, under the cap.
#                 Undo -> DRAFTED until the send starts (decision 025)
#   NEEDS_HUMAN_EDIT  failed twice in batches, or an owner edit failed the validator
#   SENDING       persisted BEFORE drafts.send is called; never sent again from here
#   SENT / NEEDS_MANUAL_CHECK   result of the send or of reconciling an unknown result
#   REPLIED / BOUNCED          from `ia sync`
# DRAFTED -> QUEUED: the owner replied REVISE to an approval email (notes go to the next batch).
# SENDING -> DRAFTED only when Gmail answered with a definite error (the message was not sent).
OUTREACH: dict[str, set[str]] = {
    "QUEUED": {"AWAITING_AI", "READY", "CANCELLED"},  # READY: owner-dictated email, no batch
    "AWAITING_AI": {"READY", "DRAFTED", "NEEDS_HUMAN_EDIT", "QUEUED", "CANCELLED"},
    "READY": {"DRAFTED", "NEEDS_HUMAN_EDIT", "CANCELLED"},
    "DRAFTED": {"READY", "DRAFTED", "APPROVED", "SENDING", "NEEDS_HUMAN_EDIT", "QUEUED",
                "CANCELLED"},
    "APPROVED": {"SENDING", "DRAFTED", "CANCELLED"},
    "NEEDS_HUMAN_EDIT": {"READY", "DRAFTED", "CANCELLED"},
    "SENDING": {"SENT", "NEEDS_MANUAL_CHECK", "DRAFTED"},
    "NEEDS_MANUAL_CHECK": {"SENT", "CANCELLED"},
    "SENT": {"REPLIED", "BOUNCED"},
    "REPLIED": {"SENT"},  # only `sync.recheck_replies`: the "reply" was an auto-reply
    "BOUNCED": set(),
    "CANCELLED": set(),
}

# Applications (decision 032). Only the owner approves (READY -> APPROVED). SUBMITTED comes from
# the owner, or from the company's own "we received your application" email.
APPLICATION: dict[str, set[str]] = {
    "PREPARING": {"READY", "SUBMITTED", "SKIPPED", "EXPIRED"},
    "READY": {"PREPARING", "APPROVED", "SUBMITTED", "SKIPPED", "EXPIRED"},
    "APPROVED": {"READY", "SUBMITTED", "SKIPPED", "EXPIRED"},
    "SUBMITTED": {"INTERVIEW", "OFFER", "REJECTED", "WITHDRAWN"},
    "INTERVIEW": {"OFFER", "REJECTED", "WITHDRAWN"},
    "OFFER": {"REJECTED", "WITHDRAWN"},
    "REJECTED": {"INTERVIEW"},  # a later email says otherwise
    "WITHDRAWN": set(),
    "SKIPPED": {"PREPARING"},
    "EXPIRED": {"PREPARING"},  # the posting came back
}

MACHINES: dict[str, dict[str, set[str]]] = {
    "batch": BATCH,
    "batch_item": BATCH_ITEM,
    "claim": CLAIM,
    "opportunity": OPPORTUNITY,
    "outreach": OUTREACH,
    "application": APPLICATION,
}


class HasStatus(Protocol):
    status: str


class InvalidTransition(Exception):
    pass


class StaleTransition(InvalidTransition):
    """Someone else changed the status after it was read; nothing was written."""


def transition(
    session: Session,
    entity_type: str,
    obj: HasStatus,
    entity_id: str,
    new_status: str,
    *,
    actor: str,
    details: dict[str, Any] | None = None,
) -> None:
    table = MACHINES[entity_type]
    old = obj.status
    if new_status not in table.get(old, set()):
        raise InvalidTransition(f"{entity_type} {entity_id}: {old} -> {new_status} not allowed")
    # Check and write in one statement (compare-and-swap): a status another process changed
    # since `obj` was read matches no row, so it is never overwritten.
    session.flush()  # a new row must be in the database first
    mapper = inspect(obj).mapper
    key = zip(mapper.primary_key, mapper.primary_key_from_instance(obj), strict=True)
    res = session.execute(
        update(mapper.class_)
        .where(*(col == val for col, val in key), mapper.class_.status == old)
        .values(status=new_status)
        .execution_options(synchronize_session=False)
    )
    if res.rowcount != 1:  # type: ignore[attr-defined]
        session.refresh(obj, ["status"])
        raise StaleTransition(
            f"{entity_type} {entity_id}: changed to {obj.status} meanwhile; "
            f"{old} -> {new_status} not applied"
        )
    set_committed_value(obj, "status", new_status)
    audit.record(
        session,
        actor=actor,
        action="transition",
        entity_type=entity_type,
        entity_id=entity_id,
        before=old,
        after=new_status,
        details=details,
    )
