"""Append-only audit log. Every state transition and owner action writes one row."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from ia.core.models import AuditLog

ACTORS = {"owner", "system", "claude_batch"}


def record(
    session: Session,
    *,
    actor: str,
    action: str,
    entity_type: str,
    entity_id: str,
    before: str | None = None,
    after: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    if actor not in ACTORS:
        raise ValueError(f"unknown actor {actor!r}; expected one of {sorted(ACTORS)}")
    row = AuditLog(
        actor=actor,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        before=before,
        after=after,
        details_json=json.dumps(details, sort_keys=True, default=str) if details else None,
    )
    session.add(row)
    return row
