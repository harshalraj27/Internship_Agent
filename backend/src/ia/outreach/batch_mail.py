"""The "[Batch ready]" email: after `ia daily` exports a batch, tell the owner which command to
run and for whom. Owner -> owner only, so it is not outreach and does not count toward the cap.
Header X-IA-Approval: status, and it starts its own thread, so the approvals poll never reads it
as a command. No batch and no new "Needs a contact" list: no email."""

from __future__ import annotations

from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.config import Config
from ia.core.models import Contact, Outreach
from ia.discovery import needs_contact
from ia.outreach import approvals, send
from ia.outreach.gmail import build_message


class Sender(Protocol):
    def send_message(self, raw: bytes, thread_id: str | None = None) -> dict[str, Any]: ...


def render(session: Session, batch_id: str) -> tuple[str, str] | None:
    """(subject, body), or None when the batch has nothing to compose."""
    rows = session.scalars(select(Outreach).where(
        Outreach.batch_id == batch_id, Outreach.status == "AWAITING_AI")
        .order_by(Outreach.id)).all()  # fmt: skip
    if not rows:
        return None
    n = f"{len(rows)} draft{'' if len(rows) == 1 else 's'}"
    lines = [f"Batch {batch_id} is ready: {n} to write.", "",
             "In Claude Code, in the Internship_Agent folder, type:", "",
             f"    process batch {batch_id}", "", "Targets:"]  # fmt: skip
    for o in rows:
        c = session.get(Contact, o.contact_id)
        who = f"{c.name} <{c.email}>" if c and c.email else (c.name if c else "?")
        if c and c.email and c.email in (c.name or ""):
            who = c.name
        lines.append(f"- {o.company_name} ({o.kind}): {who}  [outreach #{o.id}]")
    lines += ["", "Nothing is sent to anyone until you approve each email."]
    return f"[Batch ready] process batch {batch_id} ({n})", "\n".join(lines)


def notify(session: Session, cfg: Config, gm: Sender, batch_id: str | None,
           needs: list[dict[str, Any]] | None = None,
           digest: tuple[str, str] | None = None) -> str | None:  # fmt: skip
    """Send the email; returns its Gmail message ID, or None if there was nothing to say.
    `needs` (the "Needs a contact" list) is appended, or sent alone when there is no batch.
    `digest` (apply/digest.py) goes first and gives the subject."""
    mail = render(session, batch_id) if batch_id else None
    if needs:
        text = needs_contact.render(needs)
        s = "y" if len(needs) == 1 else "ies"
        mail = (mail[0], f"{mail[1]}\n\n{'-' * 40}\n\n{text}") if mail else \
            (f"[Needs a contact] {len(needs)} compan{s}", text)  # fmt: skip
    if digest:
        rest = f"\n\n{'-' * 40}\n\n{mail[1]}" if mail else ""
        mail = (digest[0], digest[1] + rest)
    if mail is None:
        return None
    me = send.owner_address(cfg)
    raw = build_message(sender=me, to=me, subject=mail[0], body=mail[1],
                        headers={approvals.HEADER: "status"})  # fmt: skip
    res = gm.send_message(raw)
    audit.record(session, actor="system", action="batch_ready_email", entity_type="batch",
                 entity_id=batch_id or "-", details={"message": res["id"]})  # fmt: skip
    return res["id"]