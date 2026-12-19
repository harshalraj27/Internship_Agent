"""CLI for Phase 3: contacts, outreach, Gmail, sync. Thin wrappers over ia.outreach.*.

Sending from the CLI shows the exact normalized email and its hash, then asks you to type the
first 8 characters of the hash: that typed confirmation is the per-email approval.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import httpx
import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import select

from ia.core.ai import claude_batch
from ia.core.config import get_config
from ia.core.db import session_scope
from ia.core.models import Contact, Outreach
from ia.outreach import compose, contacts, gmail, personal, queue, send, sync

console = Console()
contact_app = typer.Typer(no_args_is_help=True, help="Contacts you found (source required)")
outreach_app = typer.Typer(no_args_is_help=True, help="Queue, compose, review and send emails")
gmail_app = typer.Typer(no_args_is_help=True, help="Connect Gmail (OAuth, owner only)")


def _fail(msg: str) -> None:
    console.print(f"[red]{msg}[/]")
    raise typer.Exit(1)


def _gmail(http: httpx.Client) -> gmail.Gmail:
    return gmail.Gmail(get_config(), http)


# ------------------------------------------------------------------------------ contacts


@contact_app.command("add")
def contact_add(
    name: str,
    company: str,
    source: Annotated[str, typer.Option(help="where you found them, e.g. 'YC page 2026-12-08'")],
    email: Annotated[str | None, typer.Option(help="exactly as published; never guessed")] = None,
    role: str | None = None,
    source_url: str | None = None,
    found_on: Annotated[str | None, typer.Option(help="YYYY-MM-DD")] = None,
    why: Annotated[str | None, typer.Option(help="why this person (shown at review)")] = None,
) -> None:
    """Add a contact you found yourself."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            c = contacts.add(s, name=name, company=company, source=source, email=email, role=role,
                             source_url=source_url, found_on=found_on,
                             relevance_note=why)  # fmt: skip
            console.print(f"contact {c.id}: {c.name} <{c.email or 'no email'}> at {c.company_name}")
    except contacts.ContactError as e:
        _fail(str(e))


@contact_app.command("import")
def contact_import(file: Annotated[Path, typer.Argument(exists=True, dir_okay=False)]) -> None:
    """Import a CSV (company, contact_name, email, role, source, found_on, relevance_note)."""
    cfg = get_config()
    with session_scope(cfg) as s:
        rep = contacts.import_csv(s, file)
    for k in ("added", "skipped", "failed"):
        for line in getattr(rep, k):
            console.print(f"{k}: {line}")
    console.print({k: len(getattr(rep, k)) for k in ("added", "skipped", "failed")})


@contact_app.command("list")
def contact_list() -> None:
    cfg = get_config()
    with session_scope(cfg) as s:
        t = Table("id", "name", "email", "company", "role", "source", "status")
        for c in s.scalars(select(Contact).order_by(Contact.id)):
            t.add_row(str(c.id), c.name, c.email or "[dim]none[/]", c.company_name, c.role or "",
                      c.source, c.status)  # fmt: skip
        console.print(t)


@contact_app.command("greet")
def contact_greet(contact_id: int, greet_as: str) -> None:
    """Set the greeting name: emails start "Hi <greet_as>," (applies to drafts made after)."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            c = contacts.set_greeting(s, contact_id, greet_as)
            console.print(f"contact {c.id}: Hi {c.greet_as},")
    except contacts.ContactError as e:
        _fail(str(e))


@contact_app.command("blacklist")
def contact_blacklist(contact_id: int, undo: bool = False) -> None:
    """Never email this contact again (or --undo)."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            c = contacts.set_status(s, contact_id, "active" if undo else "blacklisted")
            console.print(f"contact {c.id}: {c.status}")
    except contacts.ContactError as e:
        _fail(str(e))


# ------------------------------------------------------------------------------ outreach


@outreach_app.command("setup")
def outreach_setup() -> None:
    """What the owner must provide before Gmail drafts can be created."""
    cfg = get_config()
    me = personal.load(cfg)
    console.print(f"1. Signature and attachment name in {me.path} (you write it), e.g.:\n"
                  '   signature = """\n   <Your Name>\n   <one line you choose>\n   """\n'
                  '   attachment_name = "<Your_Name>_Resume.pdf"\n'
                  f"   status: {'OK' if me.ready else 'missing'}")  # fmt: skip
    owner = cfg.secrets().ia_owner_address
    console.print(f"2. IA_OWNER_ADDRESS in .env: {'OK' if owner else 'missing'}")
    console.print(f"3. Desktop OAuth client JSON at {gmail.client_path(cfg)}: "
                  f"{'OK' if gmail.client_path(cfg).exists() else 'missing'}")  # fmt: skip
    console.print(f"4. `uv run ia gmail auth`: {'OK' if gmail.token_info(cfg) else 'not yet'}")


@outreach_app.command("queue")
def outreach_queue(
    contact_id: int,
    kind: Annotated[str, typer.Option(help="cold|referral|application|speculative|x_dm")],
    job: Annotated[int | None, typer.Option(help="opportunity id (job kinds)")] = None,
    company: Annotated[str | None, typer.Option(help="company id (speculative)")] = None,
    override: Annotated[str | None, typer.Option(help="reason to override the 7-day rule")] = None,
    variant: Annotated[str | None, typer.Option(help="resume variant to attach")] = None,
) -> None:
    """Queue one email for the next composition batch."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            o = queue.queue(s, cfg, contact_id=contact_id, kind=kind, opportunity_id=job,
                            company_id=company, override_reason=override,
                            variant_id=variant)  # fmt: skip
            console.print(f"queued outreach {o.id} ({o.kind}, {o.company_name})")
    except queue.QueueError as e:
        _fail(str(e))


@outreach_app.command("list")
def outreach_list(status: str | None = None) -> None:
    cfg = get_config()
    with session_scope(cfg) as s:
        q = select(Outreach).order_by(Outreach.id)
        if status:
            q = q.where(Outreach.status == status.upper())
        t = Table("id", "kind", "status", "company", "contact", "batch", "sent")
        for o in s.scalars(q):
            c = s.get(Contact, o.contact_id)
            t.add_row(str(o.id), o.kind, o.status, o.company_name,
                      f"{c.name} <{c.email}>" if c else "?", o.batch_id or "",
                      f"{o.sent_at:%Y-%m-%d}" if o.sent_at else "")  # fmt: skip
        console.print(t)
        console.print(compose.counts(s))


@outreach_app.command("export")
def outreach_export() -> None:
    """Export QUEUED emails as one Claude Code batch."""
    cfg = get_config()
    with session_scope(cfg) as s:
        b, problems = compose.export(s, cfg)
    for p in problems:
        console.print(f"[yellow]{p}[/]")
    if b is None:
        console.print("nothing queued")
        return
    console.print(f"Exported batch [bold]{b.id}[/] ({b.item_count} emails).")
    console.print(f"Tell Claude Code:  [bold]process batch {b.id}[/]")


@outreach_app.command("dictate")
def outreach_dictate(
    outreach_id: int,
    subject: Annotated[str, typer.Option()],
    body: Annotated[Path, typer.Option(exists=True, help="the exact email text (UTF-8)")],
    sentences: Annotated[Path, typer.Option(exists=True, help="JSON: sentences -> claims")],
    reason: Annotated[str, typer.Option(help="override reason")],
) -> None:
    """Use an email the owner wrote, word for word, for a QUEUED outreach (then `drafts`)."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            d = compose.dictate(s, cfg, outreach_id, subject=subject,
                                body=body.read_text(encoding="utf-8"),
                                sentences=json.loads(sentences.read_text(encoding="utf-8")),
                                reason=reason)  # fmt: skip
            for e in json.loads(d.errors_json):
                console.print(f"overridden: {e}", markup=False)
            console.print(f"not CONFIRMED (blocks sending): {compose.uncitable(s, d) or 'none'}")
    except compose.ComposeError as e:
        _fail(str(e))


@outreach_app.command("drafts")
def outreach_drafts() -> None:
    """Create/update Gmail drafts for READY emails (never sends)."""
    cfg = get_config()
    try:
        with httpx.Client(timeout=30) as http:
            out = send.push_drafts(cfg, _gmail(http))
    except (send.SendError, gmail.GmailError) as e:
        _fail(str(e))
    for k, v in out.items():
        for line in v:
            console.print(f"{k}: {line}")


@outreach_app.command("show")
def outreach_show(outreach_id: int) -> None:
    """The exact email waiting for approval (read back from Gmail) and its hash."""
    cfg = get_config()
    try:
        with httpx.Client(timeout=30) as http:
            r = send.review(cfg, _gmail(http), outreach_id)
    except (send.SendError, gmail.GmailError) as e:
        _fail(str(e))
    n = r.normalized
    console.print(f"[bold]This exact email is sent from {r.sender} to {', '.join(n['to'])}[/]")
    console.print(f"Subject: {n['subject']}\n\n{n['body']}\n")
    for a in n["attachments"]:
        console.print(f"attachment: {a['name']} sha256 {a['sha256'][:12]}")
    console.print(f"hash {r.live_hash}" + ("" if r.matches else " [red](changed in Gmail)[/]"))


@outreach_app.command("send")
def outreach_send(outreach_id: int) -> None:
    """Per-email approval: shows the email, you type the first 8 hash characters; it sends now
    if inside the send window and under the cap, otherwise it waits as APPROVED."""
    cfg = get_config()
    try:
        with httpx.Client(timeout=60) as http:
            gm = _gmail(http)
            r = send.review(cfg, gm, outreach_id)
            outreach_show(outreach_id)
            typed = typer.prompt("Type the first 8 characters of the hash to send (or 'no')")
            if typed.strip() != r.live_hash[:8]:
                console.print("not sent")
                raise typer.Exit(0)
            label = send.approve(cfg, gm, outreach_id, r.live_hash, via="cli")
            due = send.send_due(cfg, gm, only=outreach_id, grace=False)
    except (send.SendError, gmail.GmailError) as e:
        _fail(str(e))
    if due.sent:
        console.print(f"outreach {outreach_id}: SENT")
    else:
        why = due.held.get(outreach_id) or "; ".join(due.errors) or label
        console.print(f"outreach {outreach_id}: APPROVED ({why}); `ia approvals poll` or "
                      "`ia serve` sends it", markup=False)


@outreach_app.command("variant")
def outreach_variant(outreach_id: int, variant: str) -> None:
    """Change the resume of an email that is not written yet (QUEUED or AWAITING_AI)."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            queue.set_variant(s, outreach_id, variant)
    except queue.QueueError as e:
        _fail(str(e))
    console.print(f"outreach {outreach_id} will attach {variant}")


@outreach_app.command("cancel")
def outreach_cancel(outreach_id: int, reason: str = "cancelled by owner") -> None:
    """Cancel an email that was not sent (its Gmail draft, if any, is left for you)."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            queue.cancel(s, outreach_id, reason)
    except queue.QueueError as e:
        _fail(str(e))
    console.print(f"cancelled {outreach_id}")


@outreach_app.command("resolve")
def outreach_resolve(
    outreach_id: int,
    sent: Annotated[bool, typer.Option("--sent/--not-sent", help="what you saw in Gmail Sent")],
    note: str = "",
) -> None:
    """After NEEDS_MANUAL_CHECK: record what you found in Gmail. Never resends."""
    cfg = get_config()
    try:
        console.print(send.resolve_manual(cfg, outreach_id, sent=sent, note=note))
    except send.SendError as e:
        _fail(str(e))


@outreach_app.command("reconcile")
def outreach_reconcile() -> None:
    """Re-check SENDING / NEEDS_MANUAL_CHECK emails against Gmail Sent."""
    cfg = get_config()
    with session_scope(cfg) as s:
        ids = list(s.scalars(select(Outreach.id).where(
            Outreach.status.in_(("SENDING", "NEEDS_MANUAL_CHECK")))))  # fmt: skip
    with httpx.Client(timeout=30) as http:
        gm = _gmail(http)
        for oid in ids:
            console.print(f"{oid}: {send.reconcile(cfg, gm, oid, reason='manual reconcile')}")


# ------------------------------------------------------------------------------ gmail


@gmail_app.command("auth")
def gmail_auth() -> None:
    """Connect your Gmail (opens Google consent in your browser; scopes compose + readonly)."""
    cfg = get_config()
    try:
        with httpx.Client(timeout=30) as http:
            account = gmail.authorize(cfg, http=http)
    except gmail.GmailError as e:
        _fail(str(e))
    owner = cfg.secrets().ia_owner_address
    console.print(f"connected as {account}")
    if owner and owner.lower() != account.lower():
        _fail(f"this is not IA_OWNER_ADDRESS ({owner}); sending stays blocked until they match")


@gmail_app.command("status")
def gmail_status() -> None:
    cfg = get_config()
    info = gmail.token_info(cfg)
    console.print(json.dumps(info or {"connected": False}, indent=1))


# ------------------------------------------------------------------------------ sync


def sync_cmd(
    recheck_replies: bool = typer.Option(
        False, "--recheck-replies", help="Re-read recorded replies; auto-replies go back to SENT."
    ),
) -> None:
    """Pull replies and bounces from Gmail; queue due follow-ups."""
    cfg = get_config()
    try:
        with httpx.Client(timeout=30) as http:
            gm = _gmail(http)
            if recheck_replies:
                console.print({"reclassified_as_auto_reply": sync.recheck_replies(cfg, gm)})
            rep = sync.sync(cfg, gm)
    except (send.SendError, gmail.GmailError) as e:
        _fail(str(e))
    console.print({k: v for k, v in rep.__dict__.items()})


def batch_import_hook(batch_id: str) -> None:
    """After `ia batch import` of an email batch: push valid drafts to Gmail if connected."""
    cfg = get_config()
    with session_scope(cfg) as s:
        b = s.get(claude_batch.Batch, batch_id)
        if b is None or b.task_type != "email_compose":
            return
    if gmail.token_info(cfg) is None or not personal.load(cfg).ready:
        console.print("drafts stay READY: connect Gmail and add a signature (`ia outreach setup`)")
        return
    try:
        with httpx.Client(timeout=30) as http:
            out = send.push_drafts(cfg, _gmail(http))
        console.print(f"Gmail drafts: {len(out['drafted'])} ready for your approval")
    except (send.SendError, gmail.GmailError) as e:
        console.print(f"[yellow]drafts not pushed: {e}[/]")
