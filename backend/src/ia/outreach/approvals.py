"""Email-based approval (Phase 4 step 9, decision 018). The dashboard approval stays; this adds
a second way to give the same per-email approval: by replying to an email.

One cycle of `poll` (inside `ia serve` every 3 min, and `ia approvals poll` from Task Scheduler):

1. close   open requests whose outreach is no longer DRAFTED, whose stored draft changed, or
           whose Gmail draft was edited -> superseded (a status note says why, unless it was
           already sent, cancelled or edited elsewhere).
2. request (only with `approvals.request_emails`; off, the daily email lists them instead)
           each DRAFTED email with no request for its current hash gets ONE request email to
           the owner: subject "[Approve?] <recipient> — <subject>", the full email, and the line
           "Reply APPROVE <hash8>, SKIP, or REVISE: <notes>". Header X-IA-Approval: request.
3. read    new messages in each open request's thread. A message counts only if it carries the
           SENT label (the owner wrote it), is not one of the tool's own (stored IDs and the
           X-IA-Approval header), arrived within 48 h of the request, and its first non-empty
           line above the quoted text is exactly one of the three commands.
4. send    an accepted APPROVE is consumed atomically (UPDATE ... WHERE status='open' AND
           decided_at IS NULL), then sent through send.approve_and_send with the FULL hash, so
           every dashboard check (cap, cool-down, live Gmail draft hash) still applies. Outside
           09:00-21:00 IST, or with the daily cap used up, it is held and retried.

A lock file stops two pollers (serve + Task Scheduler) running a cycle at the same time.
Approval and status emails go only to the owner's own address and are not outreach: they never
count toward the cap. Nothing here deletes anything in Gmail.
"""

from __future__ import annotations

import html
import json
import os
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from typing import Any, Protocol

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ia.core import audit, states
from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.models import ApprovalRequest, Contact, Outreach, utcnow
from ia.discovery import settings as dsettings
from ia.outreach import compose, queue, send
from ia.outreach.gmail import GmailError, build_message, content_hash, normalize, token_warning

IST = timezone(timedelta(hours=5, minutes=30), "IST")
HEADER = "X-IA-Approval"
APPROVE = re.compile(r"APPROVE ([0-9a-f]{8})")
REVISE = re.compile(r"REVISE: (\S.*)")
QUOTE_START = re.compile(r"^(>|On .*wrote:\s*$|-{2,}\s*Original Message|-{2,}\s*Forwarded)")


class ApprovalGmail(send.GmailLike, Protocol):
    def send_message(self, raw: bytes, thread_id: str | None = None) -> dict[str, Any]: ...
    def get_message_raw(self, msg_id: str) -> bytes: ...


class Busy(Exception):
    pass


@dataclass
class Cycle:
    requested: list[str] = field(default_factory=list)
    superseded: list[str] = field(default_factory=list)
    decided: list[str] = field(default_factory=list)
    sent: list[str] = field(default_factory=list)
    held: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, list[str]]:
        return {k: v for k, v in self.__dict__.items() if v}


def settings(cfg: Config) -> dict[str, Any]:
    try:
        a = dsettings.load(cfg).get("approvals", {})
    except dsettings.SettingsError:
        a = {}
    return {"enabled": a.get("enabled", True), "request_emails": a.get("request_emails", True),
            "window": a.get("send_window", ["09:00", "21:00"]),
            "valid_hours": int(a.get("reply_valid_hours", 48)),
            "poll_seconds": int(a.get("poll_seconds", 180))}  # fmt: skip


def in_window(cfg: Config, now: datetime) -> bool:
    w0, w1 = settings(cfg)["window"]
    hm = queue.as_utc(now).astimezone(IST).strftime("%H:%M")
    return w0 <= hm < w1


# ---------------------------------------------------------------- reply parsing (pure)


def _html_text(markup: str) -> str:
    cut = re.search(r'<div[^>]*class="[^"]*gmail_quote|<blockquote', markup, re.I)
    if cut:
        markup = markup[: cut.start()]
    markup = re.sub(r"(?i)<br\s*/?>|</(div|p|li|tr|h\d)>", "\n", markup)
    markup = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", markup)
    return html.unescape(re.sub(r"<[^>]+>", "", markup))


def reply_text(raw: bytes) -> str:
    """The owner's own words: the text part (or the HTML part converted), cut at the quote."""
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    part = msg.get_body(preferencelist=("plain",))
    if part is not None:
        text = part.get_content()
    else:
        part = msg.get_body(preferencelist=("html",))
        text = _html_text(part.get_content()) if part is not None else ""
    lines = []
    for ln in text.replace("\r\n", "\n").split("\n"):
        if QUOTE_START.match(ln.strip()):
            break
        lines.append(ln.rstrip())
    return "\n".join(lines).strip()


@dataclass
class Command:
    kind: str  # approve | skip | revise
    arg: str = ""


def parse_command(text: str) -> Command | None:
    """The first non-empty line must be exactly `APPROVE <hash8>`, `SKIP` or `REVISE: <notes>`
    (REVISE notes continue on the following lines). Anything else: not a command."""
    lines = [ln.strip() for ln in text.split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    if not lines:
        return None
    first = lines[0]
    if m := APPROVE.fullmatch(first):
        return Command("approve", m.group(1))
    if first == "SKIP":
        return Command("skip")
    if m := REVISE.fullmatch(first):
        more = " ".join(x for x in lines[1:] if x)
        return Command("revise", (m.group(1) + (" " + more if more else "")).strip()[:2000])
    return None


# ---------------------------------------------------------------- lock


@contextmanager
def _lock(cfg: Config, stale_s: int = 900) -> Iterator[None]:
    p = cfg.data_dir / "approvals.lock"
    p.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            if time.time() - p.stat().st_mtime > stale_s:  # a crashed poller
                p.unlink(missing_ok=True)
                continue
            raise Busy("another approvals poll is running") from None
    else:
        raise Busy("approvals lock is held")
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        p.unlink(missing_ok=True)


# ---------------------------------------------------------------- emails to the owner


def _subject(to: str, subject: str) -> str:
    return f"[Approve?] {to} — {subject}"


def _note(cfg: Config, gm: ApprovalGmail, r: ApprovalRequest, text: str) -> None:
    """A status note in the request's thread (to the owner only), never parsed as a command."""
    me = send.owner_address(cfg)
    hs: dict[str, str] = {}
    if r.gmail_message_id:
        try:
            hs = gm.get_message_meta(r.gmail_message_id)["headers"]
        except GmailError:
            hs = {}
    ref, subj = hs.get("message-id"), hs.get("subject", "[Approve?] status")
    raw = build_message(sender=me, to=me, subject="Re: " + subj.removeprefix("Re: "),
                        body=text, in_reply_to=ref, headers={HEADER: "status"})  # fmt: skip
    res = gm.send_message(raw, r.gmail_thread_id)
    r.tool_message_ids_json = json.dumps(json.loads(r.tool_message_ids_json) + [res["id"]])


def _request_body(cfg: Config, s: Session, o: Outreach, n: dict[str, Any], full: str,
                  now: datetime) -> str:  # fmt: skip
    st = settings(cfg)
    w0, w1 = st["window"]
    atts = ", ".join(a["name"] or "?" for a in n["attachments"]) or "none"
    d = compose.last_draft(s, o.id)
    found = compose.style_warnings(s, cfg, d) if d else []
    style_lines = ["Style warnings:", *(f"- {w}" for w in found), ""] if found else []
    lines = [
        f"Approval request for outreach #{o.id} ({o.kind}, {o.company_name}).",
        "",
        f"To: {', '.join(n['to'])}",
        f"Subject: {n['subject']}",
        f"Attachment: {atts}",
        "",
        "----- the exact email -----",
        n["body"],
        "----- end -----",
        "",
        *style_lines,
        f"Content hash: {full}",
        f"Reply APPROVE {full[:8]}, SKIP, or REVISE: <notes>",
        "",
        "Put the command alone on the first line, above the quoted text. "
        f"Valid for {st['valid_hours']} h. Approved emails go out {w0}-{w1} IST only, in the "
        "recipient's morning where it is known, and count "
        f"toward the daily cap ({queue.sent_today(s, cfg, now)}/{cfg.outreach.daily_cap} "
        "sent today). You can also approve it on the dashboard.",
    ]
    warn = token_warning(cfg, now.timestamp())
    if warn:
        lines += ["", "WARNING: " + warn]
    return "\n".join(lines)


# ---------------------------------------------------------------- the cycle


def _close_stale(cfg: Config, gm: ApprovalGmail, c: Cycle) -> None:
    with session_scope(cfg) as s:
        ids = list(s.scalars(select(ApprovalRequest.id).where(ApprovalRequest.status == "open")))
    for rid in ids:
        with session_scope(cfg) as s:
            r = s.get(ApprovalRequest, rid)
            o = s.get(Outreach, r.outreach_id)  # type: ignore[union-attr]
            d = compose.last_draft(s, r.outreach_id)  # type: ignore[union-attr]
            why = None
            if o is None or o.status != "DRAFTED":
                why = f"outreach is now {o.status if o else 'gone'}"
            elif d is None or d.id != r.draft_id or d.content_hash != r.content_hash:
                why = "the draft changed; a new request follows for the new version"
            else:
                try:
                    live = content_hash(normalize(gm.get_draft_raw(d.gmail_draft_id)))  # type: ignore[arg-type]
                except GmailError as e:
                    live = None
                    if e.status != 404:
                        raise
                if live != r.content_hash:
                    why = ("the Gmail draft was edited or deleted; edit it on the dashboard or "
                           "reset it, then a new request follows")  # fmt: skip
            if why:
                r.status, r.result = "superseded", why
                if o is not None and o.status == "DRAFTED":  # else the owner already acted
                    _note(cfg, gm, r, f"This request is void: {why}. Nothing was sent.")
                c.superseded.append(f"{r.outreach_id}: {why}")


def _request_new(cfg: Config, gm: ApprovalGmail, now: datetime, c: Cycle) -> None:
    me = send.owner_address(cfg)
    with session_scope(cfg) as s:
        ids = list(s.scalars(select(Outreach.id).where(Outreach.status == "DRAFTED",
                                                       Outreach.kind != "x_dm")))  # fmt: skip
    for oid in ids:
        with session_scope(cfg) as s:
            o = s.get(Outreach, oid)
            d = compose.last_draft(s, oid)
            if o is None or d is None or not d.gmail_draft_id or not d.content_hash:
                continue
            if s.scalar(select(ApprovalRequest.id).where(
                    ApprovalRequest.outreach_id == oid,
                    ApprovalRequest.content_hash == d.content_hash)):  # fmt: skip
                continue  # one request per exact draft (expired/superseded ones included)
            try:
                n = normalize(gm.get_draft_raw(d.gmail_draft_id))
            except GmailError as e:
                if e.status != 404:
                    raise
                continue  # deleted in Gmail: nothing to approve until the owner resets it
            full = content_hash(n)
            if full != d.content_hash:
                continue  # Gmail draft edited by hand: approve impossible until reset
            contact = s.get(Contact, o.contact_id)
            to = contact.email if contact and contact.email else ", ".join(n["to"])
            r = ApprovalRequest(outreach_id=oid, draft_id=d.id, content_hash=full,
                                hash8=full[:8], status="open")  # fmt: skip
            s.add(r)
            s.flush()
            raw = build_message(sender=me, to=me, subject=_subject(to, n["subject"]),
                                body=_request_body(cfg, s, o, n, full, now),
                                headers={HEADER: "request"})  # fmt: skip
            res = gm.send_message(raw)
            r.gmail_message_id, r.gmail_thread_id = res["id"], res.get("threadId")
            r.tool_message_ids_json = json.dumps([res["id"]])
            r.sent_at = now
            audit.record(s, actor="system", action="approval_request", entity_type="outreach",
                         entity_id=str(oid), details={"hash8": r.hash8})  # fmt: skip
            c.requested.append(f"{oid} -> {to} ({r.hash8})")


def _arrived(m: dict[str, Any]) -> datetime:
    return datetime.fromtimestamp(m["internal_ms"] / 1000, UTC)


def _read_replies(cfg: Config, gm: ApprovalGmail, now: datetime, c: Cycle) -> None:
    valid = timedelta(hours=settings(cfg)["valid_hours"])
    with session_scope(cfg) as s:
        ids = list(s.scalars(select(ApprovalRequest.id).where(ApprovalRequest.status == "open")))
    for rid in ids:
        with session_scope(cfg) as s:
            r = s.get(ApprovalRequest, rid)
            assert r is not None and r.gmail_thread_id and r.sent_at
            mine = set(json.loads(r.tool_message_ids_json))
            seen = set(json.loads(r.seen_message_ids_json))
            for m in sorted(gm.get_thread_meta(r.gmail_thread_id), key=lambda x: x["internal_ms"]):
                if m["id"] in mine or m["id"] in seen:
                    continue
                seen.add(m["id"])
                r.seen_message_ids_json = json.dumps(sorted(seen))
                if m["headers"].get(HEADER.lower()) or "SENT" not in m["labels"]:
                    continue  # the tool's own note, or not written by the owner
                cmd = parse_command(reply_text(gm.get_message_raw(m["id"])))
                if cmd is None:
                    _note(cfg, gm, r, "Not understood: the first line must be exactly "
                          f"'APPROVE {r.hash8}', 'SKIP' or 'REVISE: <notes>'. Nothing was done.")
                    continue
                if _arrived(m) - queue.as_utc(r.sent_at) > valid:
                    r.status, r.result = "expired", "reply arrived after the validity window"
                    _note(cfg, gm, r, f"Too late: replies count only within {valid.days * 24} h "
                          "of the request. Nothing was sent; approve on the dashboard instead.")
                    c.decided.append(f"{r.outreach_id}: expired")
                    break
                if cmd.kind == "approve" and cmd.arg != r.hash8:
                    _note(cfg, gm, r, f"APPROVE {cmd.arg} does not match this email "
                          f"({r.hash8}). Nothing was sent.")
                    continue
                if _decide(cfg, s, gm, r, m, cmd, c):
                    break


def _decide(cfg: Config, s: Session, gm: ApprovalGmail, r: ApprovalRequest, m: dict[str, Any],
            cmd: Command, c: Cycle) -> bool:  # fmt: skip
    """Consume the request atomically; returns False if someone else already did."""
    status = {"approve": "approved_held", "skip": "skipped", "revise": "revise"}[cmd.kind]
    # approved_held: approved by email; send.approve runs in _send_held (it needs Gmail)
    res = s.execute(update(ApprovalRequest).where(
        ApprovalRequest.id == r.id, ApprovalRequest.status == "open",
        ApprovalRequest.decided_at.is_(None)).values(
        status=status, decided_at=_arrived(m), decision_message_id=m["id"],
        notes=cmd.arg or None).execution_options(synchronize_session="fetch"))  # fmt: skip
    if res.rowcount != 1:  # type: ignore[attr-defined]
        return False
    s.refresh(r)
    o = s.get(Outreach, r.outreach_id)
    assert o is not None
    audit.record(s, actor="owner", action=f"email_{cmd.kind}", entity_type="outreach",
                 entity_id=str(o.id), details={"hash8": r.hash8, "message": m["id"],
                                               "notes": cmd.arg or None})  # fmt: skip
    if cmd.kind == "skip":
        queue.cancel(s, o.id, "owner skip (email)")
        r.result = "cancelled"
        _note(cfg, gm, r, "Skipped: this email is cancelled and will not be sent.")
    elif cmd.kind == "revise":
        o.owner_notes = cmd.arg
        o.compose_attempts = 0
        states.transition(s, "outreach", o, str(o.id), "QUEUED", actor="owner",
                          details={"revise": cmd.arg})  # fmt: skip
        o.updated_at = utcnow()
        r.result = "back in the queue"
        _note(cfg, gm, r, "Back in the queue with your notes; the next batch rewrites it and "
              "you get a new request. Nothing was sent.")
    c.decided.append(f"{o.id}: {cmd.kind}")
    return True


def _send_held(cfg: Config, gm: ApprovalGmail, now: datetime, c: Cycle) -> None:
    """Email approvals follow the dashboard rule (decision 025): an approved_held request whose
    outreach is still DRAFTED is approved (DRAFTED -> APPROVED); send.send_due sends every
    APPROVED email that may go out; each request then gets one note per change."""
    with session_scope(cfg) as s:
        q = (select(ApprovalRequest).where(ApprovalRequest.status == "approved_held")
             .order_by(ApprovalRequest.decided_at))  # fmt: skip
        rows = [(r.id, r.outreach_id, r.content_hash, r.decided_at) for r in s.scalars(q)]
    for rid, oid, full, decided in rows:
        with session_scope(cfg) as s:
            o = s.get(Outreach, oid)
            pending = o is not None and o.status == "DRAFTED"
        if not pending:
            continue
        try:
            # the undo period counts from your reply, not from when it was read
            at = min(queue.as_utc(decided), now) if decided else now
            send.approve(cfg, gm, oid, full, via="email", now=at)
        except send.SendError as e:
            with session_scope(cfg) as s:
                r = s.get(ApprovalRequest, rid)
                assert r is not None
                r.status, r.result = "error", str(e)[:500]
                _note(cfg, gm, r, f"Not approved: {e}. Nothing was sent.")
            c.errors.append(f"{oid}: {e}")
    due = send.send_due(cfg, gm, now=now)
    c.errors += due.errors
    for rid, oid, _, _ in rows:
        with session_scope(cfg) as s:
            r = s.get(ApprovalRequest, rid)
            o = s.get(Outreach, oid)
            if r is None or r.status != "approved_held" or o is None:
                continue
            if o.status == "SENDING":  # a crashed send: send_due finds out what happened
                continue
            if o.status == "SENT":
                r.status, r.result = "sent", "sent"
                _note(cfg, gm, r, f"Sent ✓ {now.astimezone(IST):%Y-%m-%d %H:%M} IST")
                c.sent.append(f"{oid}")
            elif o.status == "APPROVED":
                hold = due.held.get(oid) or "approved"
                if hold == "undo period":
                    hold = "approved; it goes out in a minute"
                if r.result != hold:
                    r.result = hold
                    _note(cfg, gm, r, f"Approved ({r.hash8}); {hold}.")
                c.held.append(f"{oid}: {hold}")
            else:
                r.status, r.result = "error", f"outreach is {o.status}"
                extra = (" Check Gmail Sent, then `uv run ia outreach resolve`."
                         if o.status == "NEEDS_MANUAL_CHECK" else "")  # fmt: skip
                _note(cfg, gm, r, f"Not sent: the email is now {o.status}.{extra}")
                c.errors.append(f"{oid}: {o.status}")
    # dashboard approvals sent by this cycle
    c.sent += [x for x in due.sent if x not in c.sent]


# ---------------------------------------------------------------- heartbeat (dashboard dot)


def heartbeat_path(cfg: Config):  # noqa: ANN201 (pathlib.Path)
    return cfg.data_dir / "approvals.heartbeat.json"


def write_heartbeat(cfg: Config, *, ok: bool, error: str | None = None,
                    now: datetime | None = None) -> None:  # fmt: skip
    """Record when the approvals poller last finished a cycle. Only the time, ok, and the error
    type name are kept (no message text: it could hold an address). Never raises."""
    try:
        p = heartbeat_path(cfg)
        p.parent.mkdir(parents=True, exist_ok=True)
        at = queue.as_utc(now or utcnow()).isoformat()
        p.write_text(json.dumps({"at": at, "ok": ok, "error": error}), encoding="utf-8")
    except OSError:
        pass


def read_heartbeat(cfg: Config) -> dict[str, Any] | None:
    try:
        d = json.loads(heartbeat_path(cfg).read_text(encoding="utf-8"))
        return {"at": datetime.fromisoformat(d["at"]), "ok": bool(d["ok"]), "error": d.get("error")}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def poll(cfg: Config, gm: ApprovalGmail, *, now: datetime | None = None) -> Cycle:
    """One approvals cycle. Raises Busy if another poller holds the lock."""
    now = queue.as_utc(now or utcnow())
    c = Cycle()
    if not settings(cfg)["enabled"]:
        return c
    with _lock(cfg):
        _close_stale(cfg, gm, c)
        if settings(cfg)["request_emails"]:
            _request_new(cfg, gm, now, c)
        _read_replies(cfg, gm, now, c)
        _send_held(cfg, gm, now, c)
    return c


def send_loop(cfg: Config, stop: Any, every: int = 15) -> None:  # stop: threading.Event
    """Background sender for `ia serve`: send.send_due under the poller lock. Never raises."""
    import logging

    import httpx

    from ia.outreach import gmail

    log = logging.getLogger("ia.approvals")
    while not stop.wait(every):
        try:
            with session_scope(cfg) as s:
                if not s.scalar(select(Outreach.id).where(
                        Outreach.status.in_(("APPROVED", "SENDING")))):  # fmt: skip
                    continue
            if gmail.token_path(cfg).exists() and cfg.secrets().ia_owner_address:
                with _lock(cfg), httpx.Client(timeout=60) as http:
                    r = send.send_due(cfg, gmail.Gmail(cfg, http))
                if r.sent or r.errors:
                    log.info("send_due: sent %s errors %s", r.sent, r.errors)
        except Busy:
            pass
        except Exception as e:  # noqa: BLE001 (keep the server up; report and retry)
            log.warning("send_due failed: %s", type(e).__name__ + ": " + str(e)[:200])


def run_loop(cfg: Config, stop: Any) -> None:  # stop: threading.Event
    """Background loop for `ia serve`. Never raises; errors go to the log."""
    import logging

    import httpx

    from ia.outreach import gmail

    log = logging.getLogger("ia.approvals")
    every = settings(cfg)["poll_seconds"]
    while not stop.wait(5):
        try:
            if gmail.token_path(cfg).exists() and cfg.secrets().ia_owner_address:
                with httpx.Client(timeout=30) as http:
                    c = poll(cfg, gmail.Gmail(cfg, http))
                write_heartbeat(cfg, ok=True)
                if c.as_dict():
                    log.info("approvals: %s", c.as_dict())
        except Busy:
            pass
        except Exception as e:  # noqa: BLE001 (keep the server up; report and retry)
            write_heartbeat(cfg, ok=False, error=type(e).__name__)
            log.warning("approvals poll failed: %s", type(e).__name__ + ": " + str(e)[:200])
        if stop.wait(every):
            break
