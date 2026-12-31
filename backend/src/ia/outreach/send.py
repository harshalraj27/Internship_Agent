"""Gmail drafts, the one owner approval, and the send.

push_drafts      READY outreach -> a Gmail draft (created, or updated in place after an edit).
                 The draft is read back from Gmail and its normalized content hash stored.
                 -> DRAFTED (shown in the Approval queue / Today page).
review           re-reads the Gmail draft and returns the exact email + its live hash.
approve_and_send the owner approves the hash they were shown. The backend re-reads the draft;
                 the live hash must equal the shown hash AND the stored (validated) hash, so an
                 edit anywhere after it was shown voids the approval. Then, in this order:
                   1. Approval row + status SENDING + send_attempted_at, COMMITTED;
                   2. drafts.send;
                   3. SENT with message/thread IDs.
                 A definite Gmail error (4xx) -> back to DRAFTED (it was not sent). A timeout,
                 5xx or network error -> reconcile. Nothing is ever sent twice from here.
reconcile        draft gone + a sent message to that address with that subject after the
                 attempt -> SENT; otherwise NEEDS_MANUAL_CHECK (the owner looks in Gmail).
                 send_due runs it for emails left in SENDING by a crash (STUCK_AFTER).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ia.core import audit, states
from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.models import (
    Approval,
    Contact,
    EmailDraft,
    EmailEvent,
    Opportunity,
    Outreach,
    utcnow,
)
from ia.outreach import compose, personal, queue, window
from ia.outreach.gmail import Attachment, GmailError, build_message, content_hash, normalize

# Longer than a send can take (60 s timeout), so a send still in progress is never judged.
STUCK_AFTER = timedelta(minutes=5)


class GmailLike(Protocol):
    def create_draft(self, raw: bytes, thread_id: str | None = None) -> dict[str, Any]: ...
    def update_draft(self, draft_id: str, raw: bytes, thread_id: str | None = None) -> dict: ...
    def get_draft_raw(self, draft_id: str) -> bytes: ...
    def send_draft(self, draft_id: str) -> dict[str, Any]: ...
    def list_messages(self, q: str, max_results: int = 20) -> list[str]: ...
    def get_message_meta(self, msg_id: str) -> dict[str, Any]: ...
    def get_message_raw(self, msg_id: str) -> bytes: ...
    def get_thread_meta(self, thread_id: str) -> list[dict[str, Any]]: ...


class SendError(Exception):
    pass


def owner_address(cfg: Config) -> str:
    a = cfg.secrets().ia_owner_address
    if not a:
        raise SendError("IA_OWNER_ADDRESS is not set in .env (your own Gmail address)")
    return a.strip()


def event(session: Session, o: Outreach, kind: str, msg_id: str | None = None, **details) -> None:
    session.add(
        EmailEvent(
            outreach_id=o.id,
            kind=kind,
            gmail_message_id=msg_id,
            details_json=json.dumps(details, default=str) if details else None,
        )
    )


def _usable(d: EmailDraft) -> bool:
    return not json.loads(d.errors_json) or bool(d.override_reason)


def _raw_for(session: Session, cfg: Config, gm: GmailLike, o: Outreach, d: EmailDraft) -> tuple[
    bytes, str | None
]:  # fmt: skip
    c = session.get(Contact, o.contact_id)
    assert c is not None and c.email
    thread_id = reply_to = None
    if o.kind == "followup" and o.parent_id:
        parent = session.get(Outreach, o.parent_id)
        assert parent is not None
        thread_id = parent.gmail_thread_id
        if parent.gmail_message_id:
            reply_to = gm.get_message_meta(parent.gmail_message_id)["headers"].get("message-id")
    att = None
    if d.attachment_path:
        p = Path(d.attachment_path)
        if not p.exists():
            raise SendError(f"attachment missing: {p}")
        att = Attachment(p, d.attachment_name or "Resume.pdf")
    subject = d.subject
    if o.kind == "followup":
        parent_d = compose.sent_draft(session, session.get(Outreach, o.parent_id))  # type: ignore[arg-type]
        if parent_d is not None:
            subject = "Re: " + parent_d.subject
    raw = build_message(sender=owner_address(cfg), to=c.email, subject=subject, body=d.body,
                        attachment=att, in_reply_to=reply_to)  # fmt: skip
    return raw, thread_id


def push_drafts(cfg: Config, gm: GmailLike) -> dict[str, list[str]]:
    """Create/update Gmail drafts for READY outreach. Never sends."""
    out: dict[str, list[str]] = {"drafted": [], "skipped": []}
    me = personal.load(cfg)
    if not me.ready:
        raise SendError(f"no signature yet: write it in {me.path} (see `ia outreach setup`)")
    owner_address(cfg)
    with session_scope(cfg) as s:
        ids = list(s.scalars(select(Outreach.id).where(Outreach.status == "READY",
                                                       Outreach.kind != "x_dm")))  # fmt: skip
    for oid in ids:
        with session_scope(cfg) as s:
            o = s.get(Outreach, oid)
            d = compose.last_draft(s, oid)
            if o is None or d is None or not _usable(d):
                out["skipped"].append(f"{oid}: no valid draft")
                continue
            bad = compose.uncitable(s, d)
            dictated = d.origin == compose.DICTATED
            # A dictated draft may wait in Gmail for a claim; approve_and_send still refuses it.
            if bad and not dictated:
                out["skipped"].append(f"{oid}: cites claims no longer CONFIRMED {bad}; edit it")
                continue
            if not dictated:  # dictated: the owner's exact text, never re-rendered
                d.body = compose.render_body(s.get(Contact, o.contact_id).greet_as,  # type: ignore[union-attr]
                                             [compose.EmailSentence.model_validate(x)
                                              for x in json.loads(d.sentences_json)],
                                             me.signature, o.kind)  # fmt: skip
            raw, thread_id = _raw_for(s, cfg, gm, o, d)
            if d.gmail_draft_id:
                try:
                    res = gm.update_draft(d.gmail_draft_id, raw, thread_id)
                except GmailError as e:
                    if e.status != 404:
                        raise
                    res = gm.create_draft(raw, thread_id)  # owner deleted it in Gmail
            else:
                res = gm.create_draft(raw, thread_id)
            d.gmail_draft_id = res["id"]
            d.content_hash = content_hash(normalize(gm.get_draft_raw(d.gmail_draft_id)))
            event(s, o, "draft_saved", draft=d.gmail_draft_id, version=d.version)
            try:
                states.transition(s, "outreach", o, str(o.id), "DRAFTED", actor="system",
                                  details={"hash": d.content_hash,
                                           "version": d.version})  # fmt: skip
            except states.InvalidTransition as e:  # e.g. skipped while Gmail saved the draft
                s.rollback()
                out["skipped"].append(f"{oid}: {e}")
                continue
            o.updated_at = utcnow()
            out["drafted"].append(f"{oid} -> draft {d.gmail_draft_id}")
    return out


@dataclass
class Review:
    outreach_id: int
    sender: str
    normalized: dict[str, Any]
    live_hash: str
    stored_hash: str | None

    @property
    def matches(self) -> bool:
        return self.live_hash == self.stored_hash


def review(cfg: Config, gm: GmailLike, outreach_id: int) -> Review:
    with session_scope(cfg) as s:
        o = s.get(Outreach, outreach_id)
        if o is not None and o.kind == "x_dm":
            raise SendError(f"outreach {outreach_id} is an X DM: the owner sends it in X")
        if o is None or o.status not in ("DRAFTED", "APPROVED"):
            raise SendError(f"outreach {outreach_id} is not waiting for approval")
        d = compose.last_draft(s, outreach_id)
        assert d is not None and d.gmail_draft_id
        draft_id, stored = d.gmail_draft_id, d.content_hash
    n = normalize(gm.get_draft_raw(draft_id))
    return Review(outreach_id, owner_address(cfg), n, content_hash(n), stored)


def _suppressed(s: Session, o: Outreach) -> str | None:
    if o.kind != "followup":
        return None
    parent = s.get(Outreach, o.parent_id)
    if parent is None or parent.status != "SENT":
        return f"the original email is {parent.status if parent else 'missing'}"
    if parent.opportunity_id:
        opp = s.get(Opportunity, parent.opportunity_id)
        if opp is not None and opp.status == "CLOSED":
            return "the job is closed"
    return None


def _check(s: Session, cfg: Config, gm: GmailLike, o: Outreach | None, outreach_id: int,
           shown_hash: str, now, *, want: str, cap: bool) -> tuple[Contact, EmailDraft, str]:  # noqa: ANN001
    """Every check an approval and a send share. Returns (contact, draft, live hash)."""
    if o is not None and o.kind == "x_dm":
        raise SendError(f"outreach {outreach_id} is an X DM: the owner sends it in X")
    if o is None or o.status != want:
        what = "waiting for approval" if want == "DRAFTED" else "approved"
        raise SendError(f"outreach {outreach_id} is not {what}")
    c = s.get(Contact, o.contact_id)
    assert c is not None
    if c.status != "active" or not c.email:
        raise SendError(f"contact {c.id} is {c.status}" + ("" if c.email else ", no email"))
    why = _suppressed(s, o)
    if why:
        raise SendError(f"follow-up suppressed: {why}")
    if cap:
        n = queue.sent_today(s, cfg, now)
        if n >= cfg.outreach.daily_cap:
            raise SendError(f"daily cap reached ({n}/{cfg.outreach.daily_cap} today)")
    last = queue.in_cooldown(s, cfg, c.id, now)
    if last and o.kind != "followup" and not o.cooldown_override:
        raise SendError(f"{c.email} was emailed on {last:%Y-%m-%d} (cool-down)")
    d = compose.last_draft(s, o.id)
    assert d is not None and d.gmail_draft_id
    if not _usable(d):
        raise SendError("the current draft has validator errors and no override")
    bad = compose.uncitable(s, d)
    if bad:
        raise SendError(f"the draft cites claims that are no longer CONFIRMED: {bad}")
    if shown_hash != d.content_hash:
        raise SendError("the email changed since it was shown; reload and review again")
    try:
        live = content_hash(normalize(gm.get_draft_raw(d.gmail_draft_id)))
    except GmailError as e:
        if e.status != 404:  # Gmail unreachable: not this email's fault, retried later
            raise
        raise SendError("the Gmail draft was deleted in Gmail; reset the draft, then review "
                        "it again") from None  # fmt: skip
    if live != shown_hash:
        raise SendError(
            "the Gmail draft was edited after it was shown (approval void); "
            "edit in the dashboard, or reset the draft, then review again"
        )
    return c, d, live


def approve_and_send(
    cfg: Config,
    gm: GmailLike,
    outreach_id: int,
    shown_hash: str,
    *,
    now=None,  # noqa: ANN001
    approved: bool = False,
) -> str:
    """Send now. Returns the final status. `approved=False`: a DRAFTED email, approved and sent
    in one step (tests, and the building block). `approved=True`: an APPROVED email whose
    Approval row already exists (send_due); it is claimed atomically, so two pollers can never
    both send it."""
    now = now or utcnow()
    with session_scope(cfg) as s:
        o = s.get(Outreach, outreach_id)
        c, d, live = _check(s, cfg, gm, o, outreach_id, shown_hash, now,
                            want="APPROVED" if approved else "DRAFTED", cap=True)  # fmt: skip
        assert o is not None
        if approved:
            res = s.execute(update(Outreach).where(Outreach.id == o.id,
                                                   Outreach.status == "APPROVED")
                            .values(status="SENDING")
                            .execution_options(synchronize_session=False))  # fmt: skip
            if res.rowcount != 1:  # type: ignore[attr-defined]
                raise SendError(f"outreach {outreach_id} is already being sent")
            s.refresh(o)
            audit.record(s, actor="system", action="transition", entity_type="outreach",
                         entity_id=str(o.id), before="APPROVED", after="SENDING",
                         details={"hash": live})  # fmt: skip
        else:
            s.add(Approval(outreach_id=o.id, draft_id=d.id, content_hash=live, approved_at=now))
            audit.record(s, actor="owner", action="approve_send", entity_type="outreach",
                         entity_id=str(o.id), details={"hash": live, "to": c.email})  # fmt: skip
            try:
                states.transition(s, "outreach", o, str(o.id), "SENDING", actor="owner")
            except states.InvalidTransition as e:
                raise SendError(str(e)) from None
        o.send_attempted_at, o.updated_at = now, now
        event(s, o, "send_attempt", draft=d.gmail_draft_id, hash=live)
        draft_id = d.gmail_draft_id
    # committed: SENDING is on disk before Gmail is called

    try:
        res = gm.send_draft(draft_id)
    except GmailError as e:
        if e.definite:
            return _not_sent(cfg, outreach_id, str(e))
        return reconcile(cfg, gm, outreach_id, reason=str(e))
    return _mark_sent(cfg, outreach_id, res["id"], res.get("threadId"), via="send")


# ------------------------------------------------- approve / undo / send_due (decision 025)


def approve(cfg: Config, gm: GmailLike, outreach_id: int, shown_hash: str, *, via: str,
            now=None) -> str:  # noqa: ANN001  # fmt: skip
    """The owner approves the exact hash they were shown: DRAFTED -> APPROVED. Nothing is sent
    here; `send_due` sends it after the undo grace period, inside the send window and under the
    daily cap. Returns a short label ("sends 09:00")."""
    now = now or utcnow()
    with session_scope(cfg) as s:
        o = s.get(Outreach, outreach_id)
        c, d, live = _check(s, cfg, gm, o, outreach_id, shown_hash, now, want="DRAFTED",
                            cap=False)  # fmt: skip
        assert o is not None
        s.add(Approval(outreach_id=o.id, draft_id=d.id, content_hash=live, approved_at=now))
        audit.record(s, actor="owner", action="approve", entity_type="outreach",
                     entity_id=str(o.id),
                     details={"hash": live, "to": c.email, "via": via})  # fmt: skip
        try:
            states.transition(s, "outreach", o, str(o.id), "APPROVED", actor="owner",
                              details={"via": via})  # fmt: skip
        except states.InvalidTransition as e:  # skipped or edited while Gmail was read
            raise SendError(str(e)) from None
        o.updated_at = now
        tz = window.zone(s, o.company_id)
    return window.label(window.eta(cfg, now, now, tz), now)


def current_approval(s: Session, oid: int) -> Approval | None:
    return s.scalar(select(Approval).where(Approval.outreach_id == oid,
                                           Approval.consumed_at.is_(None))
                    .order_by(Approval.id.desc()).limit(1))  # fmt: skip


def undo(cfg: Config, outreach_id: int, *, now=None) -> None:  # noqa: ANN001
    """APPROVED -> DRAFTED until the send starts. An email approval of it is closed too."""
    from ia.core.models import ApprovalRequest

    now = now or utcnow()
    with session_scope(cfg) as s:
        res = s.execute(update(Outreach).where(Outreach.id == outreach_id,
                                               Outreach.status == "APPROVED")
                        .values(status="DRAFTED", updated_at=now)
                        .execution_options(synchronize_session=False))  # fmt: skip
        if res.rowcount != 1:  # type: ignore[attr-defined]
            o = s.get(Outreach, outreach_id)
            raise SendError(f"outreach {outreach_id} is {o.status if o else 'missing'}; "
                            "only an approved email that has not started sending can be undone")
        audit.record(s, actor="owner", action="transition", entity_type="outreach",
                     entity_id=str(outreach_id), before="APPROVED", after="DRAFTED",
                     details={"undo": True})  # fmt: skip
        a = current_approval(s, outreach_id)
        if a is not None:
            a.consumed_at, a.result = now, "undone"
        for r in s.scalars(select(ApprovalRequest).where(
                ApprovalRequest.outreach_id == outreach_id,
                ApprovalRequest.status == "approved_held")):  # fmt: skip
            r.status, r.result = "superseded", "undone on the dashboard; nothing was sent"


def hold_reason(cfg: Config, s: Session, approved_at, now,  # noqa: ANN001
                company_id: str | None = None) -> str | None:  # fmt: skip
    """Why an approved email cannot go out yet (None: it can)."""
    if queue.as_utc(now) < queue.as_utc(approved_at) + timedelta(
            seconds=window.undo_seconds(cfg)):  # fmt: skip
        return "undo period"
    if not window.in_window(cfg, now):
        w0, w1 = window.bounds(cfg)
        return f"held: outside {w0}-{w1} IST; it goes out at {w0}"
    if queue.sent_today(s, cfg, now) >= cfg.outreach.daily_cap:
        return f"held: daily cap reached ({cfg.outreach.daily_cap}); it goes out tomorrow"
    at = window.eta(cfg, approved_at, now, window.zone(s, company_id))
    if at > queue.as_utc(now):
        return f"held for the recipient's morning: {window.label(at, now)}"
    return None


@dataclass
class DueResult:
    sent: list[str]
    held: dict[int, str]
    errors: list[str]


def _recover_stuck(cfg: Config, gm: GmailLike, now, out: DueResult) -> None:  # noqa: ANN001
    """Emails left in SENDING because the process died after claiming them. Gmail says what
    happened: it is recorded as SENT, or handed to the owner. Never sends."""
    with session_scope(cfg) as s:
        ids = list(s.scalars(select(Outreach.id).where(
            Outreach.status == "SENDING", Outreach.send_attempted_at <= now - STUCK_AFTER)
            .order_by(Outreach.id)))  # fmt: skip
    for oid in ids:
        try:
            status = reconcile(cfg, gm, oid, reason="stuck in SENDING", must_verify=True)
        except GmailError as e:  # Gmail did not answer: still unknown, try again next time
            out.errors.append(f"{oid}: stuck in SENDING; {e}")
            continue
        (out.sent if status == "SENT" else out.errors).append(
            str(oid) if status == "SENT" else f"{oid}: {status}")  # fmt: skip


def send_due(cfg: Config, gm: GmailLike, *, now=None, only: int | None = None,
             grace: bool = True) -> DueResult:  # noqa: ANN001  # fmt: skip
    """Send every APPROVED email that may go out now, oldest approval first. One that fails its
    checks (draft edited in Gmail, contact blacklisted...) goes back to DRAFTED with the reason,
    so the owner sees it again. `grace=False` skips the undo period and the wait for the
    recipient's morning (the CLI, where the owner typed the hash). Emails stuck in SENDING are
    settled first (not with `only`)."""
    now = now or utcnow()
    out = DueResult([], {}, [])
    if only is None:
        _recover_stuck(cfg, gm, now, out)
    with session_scope(cfg) as s:
        q = select(Outreach.id).where(Outreach.status == "APPROVED")
        if only is not None:
            q = q.where(Outreach.id == only)
        order = []
        for oid in s.scalars(q):
            a = current_approval(s, oid)
            if a is not None:
                order.append((queue.as_utc(a.approved_at), oid, a.content_hash))
        order.sort()
    for approved_at, oid, h in order:
        with session_scope(cfg) as s:
            o = s.get(Outreach, oid)
            why = hold_reason(cfg, s, approved_at if grace else approved_at - timedelta(days=1),
                              now, o.company_id if o else None)  # fmt: skip
        if why:
            out.held[oid] = why
            continue
        try:
            status = approve_and_send(cfg, gm, oid, h, now=now, approved=True)
            (out.sent if status == "SENT" else out.errors).append(
                str(oid) if status == "SENT" else f"{oid}: {status}")  # fmt: skip
        except SendError as e:
            out.errors.append(f"{oid}: {e}")
            if "already being sent" not in str(e):
                with session_scope(cfg) as s:  # back to the owner, with the reason
                    o = s.get(Outreach, oid)
                    if o is not None and o.status == "APPROVED":
                        a = current_approval(s, oid)
                        if a is not None:
                            a.consumed_at, a.result = now, "not_sent"
                        o.last_errors_json = json.dumps([str(e)[:300]])
                        event(s, o, "send_error", error=str(e)[:300])
                        try:
                            states.transition(s, "outreach", o, str(oid), "DRAFTED",
                                              actor="system",
                                              details={"error": str(e)[:300]})  # fmt: skip
                        except states.InvalidTransition:  # the owner undid or skipped it
                            s.rollback()
    return out


def opened(cfg: Config, outreach_id: int, shown_hash: str) -> None:
    """The owner opened (read) this exact version on the dashboard: bulk approve needs it."""
    with session_scope(cfg) as s:
        o = s.get(Outreach, outreach_id)
        d = compose.last_draft(s, outreach_id)
        if o is None or d is None or d.content_hash != shown_hash:
            raise SendError("the email changed; reload it")
        if not was_opened(s, outreach_id, shown_hash):
            event(s, o, "opened", hash=shown_hash)


def was_opened(s: Session, outreach_id: int, h: str) -> bool:
    for (dj,) in s.execute(select(EmailEvent.details_json).where(
            EmailEvent.outreach_id == outreach_id, EmailEvent.kind == "opened")):  # fmt: skip
        if dj and json.loads(dj).get("hash") == h:
            return True
    return False


def _consume(s: Session, o: Outreach, result: str) -> None:
    a = s.scalar(select(Approval).where(Approval.outreach_id == o.id,
                                        Approval.consumed_at.is_(None))
                 .order_by(Approval.id.desc()).limit(1))  # fmt: skip
    if a is not None:
        a.consumed_at, a.result = utcnow(), result


def _mark_sent(cfg: Config, oid: int, msg_id: str, thread_id: str | None, *, via: str) -> str:
    with session_scope(cfg) as s:
        o = s.get(Outreach, oid)
        assert o is not None
        if o.status == "SENT":  # already settled by _recover_stuck
            return o.status
        o.gmail_message_id, o.gmail_thread_id = msg_id, thread_id
        o.sent_at = o.send_attempted_at or utcnow()
        o.updated_at = utcnow()
        _consume(s, o, "sent")
        event(s, o, "sent", msg_id, via=via, thread=thread_id)
        states.transition(s, "outreach", o, str(o.id), "SENT", actor="system",
                          details={"message": msg_id, "via": via})  # fmt: skip
        return o.status


def _not_sent(cfg: Config, oid: int, why: str) -> str:
    with session_scope(cfg) as s:
        o = s.get(Outreach, oid)
        assert o is not None
        if o.status != "SENDING":  # already settled by _recover_stuck
            return o.status
        _consume(s, o, "not_sent")
        o.send_attempted_at = None  # nothing went out: it does not count toward the cap
        event(s, o, "send_error", error=why[:300])
        states.transition(s, "outreach", o, str(o.id), "DRAFTED", actor="system",
                          details={"error": why[:300]})  # fmt: skip
        return o.status


def reconcile(cfg: Config, gm: GmailLike, oid: int, *, reason: str = "",
              must_verify: bool = False) -> str:  # fmt: skip
    """`must_verify`: raise if Gmail cannot say whether the draft still exists, instead of
    asking the owner to check."""
    with session_scope(cfg) as s:
        o = s.get(Outreach, oid)
        assert o is not None
        if o.status not in ("SENDING", "NEEDS_MANUAL_CHECK"):
            return o.status
        d = compose.last_draft(s, oid)
        c = s.get(Contact, o.contact_id)
        assert d is not None and c is not None
        draft_id, email = d.gmail_draft_id, c.email
        subject = d.subject if o.kind != "followup" else None
        attempted = queue.as_utc(o.send_attempted_at or utcnow())
    draft_gone = False
    try:
        gm.get_draft_raw(draft_id)  # type: ignore[arg-type]
    except GmailError as e:
        draft_gone = e.status == 404
        if must_verify and not draft_gone:
            raise
    found = None
    if draft_gone:
        after = int((attempted - timedelta(minutes=2)).timestamp())
        q = f"in:sent to:{email} after:{after}"
        if subject:
            q += f' subject:"{subject}"'
        for mid in gm.list_messages(q, max_results=5):
            meta = gm.get_message_meta(mid)
            if subject is None or meta["headers"].get("subject", "").endswith(subject):
                found = meta
                break
    if found:
        return _mark_sent(cfg, oid, found["id"], found.get("thread_id"), via="reconcile")
    with session_scope(cfg) as s:
        o = s.get(Outreach, oid)
        assert o is not None
        event(s, o, "manual_check", reason=reason[:300], draft_gone=draft_gone)
        if o.status == "SENDING":
            _consume(s, o, "unknown")
            states.transition(s, "outreach", o, str(o.id), "NEEDS_MANUAL_CHECK", actor="system",
                              details={"reason": reason[:300]})  # fmt: skip
        return o.status


def resolve_manual(cfg: Config, oid: int, *, sent: bool, note: str) -> str:
    """Owner looked in Gmail: it was sent (SENT) or it was not (CANCELLED; never resent)."""
    with session_scope(cfg) as s:
        o = s.get(Outreach, oid)
        if o is None or o.status != "NEEDS_MANUAL_CHECK":
            raise SendError(f"outreach {oid} is not waiting for a manual check")
        audit.record(s, actor="owner", action="manual_check", entity_type="outreach",
                     entity_id=str(oid), details={"sent": sent, "note": note})  # fmt: skip
        if sent:
            o.sent_at = o.send_attempted_at or utcnow()
        else:
            o.send_attempted_at = None
        states.transition(s, "outreach", o, str(oid), "SENT" if sent else "CANCELLED",
                          actor="owner", details={"note": note})  # fmt: skip
        return o.status
