"""`ia sync`: replies and bounces from Gmail, then due follow-ups (Phase 4 essentials).

Replies   for each SENT email, read its thread (metadata only: From/Subject/Date, never the
          body). A message not sent by the owner and not a delivery failure -> REPLIED.
Bounces   a delivery-failure message (mailer-daemon/postmaster, or an X-Failed-Recipients
          header naming the contact) in the thread or in the inbox -> BOUNCED.
Follow-ups one per email, `followup_after_days` (7) after it was sent, queued for the next
          batch and approved like any email. Suppressed (never queued, and cancelled if already
          queued) on reply, bounce, closed job, blacklisted contact, or follow-ups disabled.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit, states
from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.models import Contact, EmailEvent, Opportunity, Outreach, utcnow
from ia.outreach.queue import as_utc
from ia.outreach.send import GmailLike, event, owner_address

BOUNCE_FROM = ("mailer-daemon@", "postmaster@")
FOLLOWUP_OPEN = ("QUEUED", "AWAITING_AI", "READY", "DRAFTED", "NEEDS_HUMAN_EDIT")


@dataclass
class SyncReport:
    replied: list[str] = field(default_factory=list)
    bounced: list[str] = field(default_factory=list)
    followups_queued: list[str] = field(default_factory=list)
    followups_cancelled: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _is_bounce(meta: dict) -> bool:
    frm = meta["headers"].get("from", "").lower()
    return any(b in frm for b in BOUNCE_FROM) or "x-failed-recipients" in meta["headers"]


def _seen(s: Session, msg_id: str) -> bool:
    return s.scalar(select(EmailEvent.id).where(EmailEvent.gmail_message_id == msg_id)) is not None


def _mark(s: Session, o: Outreach, status: str, meta: dict) -> None:
    when = datetime.fromtimestamp(meta["internal_ms"] / 1000, UTC) if meta["internal_ms"] else None
    event(s, o, "reply" if status == "REPLIED" else "bounce", meta["id"],
          sender=meta["headers"].get("from"), date=meta["headers"].get("date"))  # fmt: skip
    if o.status == "SENT":
        states.transition(s, "outreach", o, str(o.id), status, actor="system",
                          details={"message": meta["id"]})  # fmt: skip
        if status == "REPLIED":
            o.replied_at = when or utcnow()


def _root(s: Session, o: Outreach) -> Outreach:
    return s.get(Outreach, o.parent_id) if o.kind == "followup" and o.parent_id else o  # type: ignore[return-value]


def sync(cfg: Config, gm: GmailLike, *, now: datetime | None = None) -> SyncReport:
    rep = SyncReport()
    now = now or utcnow()
    me = owner_address(cfg).lower()
    with session_scope(cfg) as s:
        sent = [(o.id, o.gmail_thread_id) for o in s.scalars(
            select(Outreach).where(Outreach.status == "SENT", Outreach.gmail_thread_id.is_not(None))
        )]  # fmt: skip
    for oid, thread_id in sent:
        try:
            msgs = gm.get_thread_meta(thread_id)  # type: ignore[arg-type]
        except Exception as e:  # one bad thread must not stop the sync
            rep.errors.append(f"outreach {oid}: {e}")
            continue
        with session_scope(cfg) as s:
            o = s.get(Outreach, oid)
            assert o is not None
            ours = {x.gmail_message_id for x in s.scalars(
                select(Outreach).where(Outreach.gmail_thread_id == thread_id))}  # fmt: skip
            for m in msgs:
                if m["id"] in ours or "SENT" in m["labels"] or _seen(s, m["id"]):
                    continue
                if me in m["headers"].get("from", "").lower():
                    continue
                if o.status != "SENT":
                    break
                if _is_bounce(m):
                    _mark(s, o, "BOUNCED", m)
                    rep.bounced.append(f"{oid}")
                else:
                    _mark(s, o, "REPLIED", m)
                    rep.replied.append(f"{oid}")
                root = _root(s, o)
                if root is not o and root.status == "SENT":  # a reply to the follow-up
                    states.transition(s, "outreach", root, str(root.id), "REPLIED", actor="system")
            o.last_synced_at = now

    # bounces that arrive outside the thread (X-Failed-Recipients names the contact)
    after = int((now - timedelta(days=30)).timestamp())
    try:
        ids = gm.list_messages(f"from:(mailer-daemon OR postmaster) after:{after}", 20)
    except Exception as e:
        ids = []
        rep.errors.append(f"bounce search: {e}")
    for mid in ids:
        with session_scope(cfg) as s:
            if _seen(s, mid):
                continue
            meta = gm.get_message_meta(mid)
            failed = meta["headers"].get("x-failed-recipients", "").lower()
            if not failed:
                continue
            for c in s.scalars(select(Contact).where(Contact.email.is_not(None))):
                if c.email and c.email in failed:
                    o = s.scalar(select(Outreach).where(Outreach.contact_id == c.id,
                                                        Outreach.status == "SENT")
                                 .order_by(Outreach.sent_at.desc()).limit(1))  # fmt: skip
                    if o is not None:
                        _mark(s, o, "BOUNCED", meta)
                        rep.bounced.append(f"{o.id}")
                    break

    with session_scope(cfg) as s:
        _followups(s, cfg, now, rep)
    return rep


def _followups(s: Session, cfg: Config, now: datetime, rep: SyncReport) -> None:
    # cancel open follow-ups whose reason went away
    for f in s.scalars(select(Outreach).where(Outreach.kind == "followup",
                                              Outreach.status.in_(FOLLOWUP_OPEN))):  # fmt: skip
        why = suppression(s, cfg, s.get(Outreach, f.parent_id))  # type: ignore[arg-type]
        if why:
            states.transition(s, "outreach", f, str(f.id), "CANCELLED", actor="system",
                              details={"suppressed": why})  # fmt: skip
            rep.followups_cancelled.append(f"{f.id}: {why}")
    if not cfg.outreach.followups_enabled:
        return
    due = now - timedelta(days=cfg.outreach.followup_after_days)
    has_child = select(Outreach.parent_id).where(Outreach.parent_id.is_not(None))
    for o in s.scalars(select(Outreach).where(
        Outreach.status == "SENT", Outreach.kind != "followup", Outreach.id.not_in(has_child)
    )):  # fmt: skip
        if o.sent_at is None or as_utc(o.sent_at) > due or suppression(s, cfg, o):
            continue
        f = Outreach(kind="followup", opportunity_id=None, company_id=o.company_id,
                     company_name=o.company_name, contact_id=o.contact_id, parent_id=o.id,
                     status="QUEUED", variant_id=None, compose_attempts=0)  # fmt: skip
        s.add(f)
        s.flush()
        audit.record(s, actor="system", action="followup_queue", entity_type="outreach",
                     entity_id=str(f.id), after="QUEUED", details={"parent": o.id})  # fmt: skip
        rep.followups_queued.append(f"{f.id} (for {o.id})")


def suppression(s: Session, cfg: Config, parent: Outreach | None) -> str | None:
    if parent is None:
        return "original email missing"
    if not cfg.outreach.followups_enabled:
        return "follow-ups disabled"
    if parent.status != "SENT":
        return f"original is {parent.status}"
    c = s.get(Contact, parent.contact_id)
    if c is None or c.status != "active":
        return "contact blacklisted"
    if parent.opportunity_id:
        opp = s.get(Opportunity, parent.opportunity_id)
        if opp is not None and opp.status == "CLOSED":
            return "job closed"
    return None
