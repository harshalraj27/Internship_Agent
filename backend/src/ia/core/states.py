"""State machines: one allowed-transition table per entity, one function to move between states.

Nothing else in the code assigns `.status` directly; it calls `transition()`, which
checks the table and writes the audit log. Later phases add their tables here
(opportunity, outreach, approval...).
"""

from __future__ import annotations

from typing import Any, Protocol

from sqlalchemy.orm import Session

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

MACHINES: dict[str, dict[str, set[str]]] = {
    "batch": BATCH,
    "batch_item": BATCH_ITEM,
    "claim": CLAIM,
    "opportunity": OPPORTUNITY,
}


class HasStatus(Protocol):
    status: str


class InvalidTransition(Exception):
    pass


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
    obj.status = new_status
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
