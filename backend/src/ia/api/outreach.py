"""Phase 3 endpoints: contacts, outreach (queue, edit, review, approve & send), sync, and the
Today / Pipeline / Batches views. Owner actions use the JSON + allowed-origin guard.

Approving (POST /outreach/{id}/approve, /send, /outreach/approve-bulk) never sends by itself:
it moves the email to APPROVED for the exact hash the owner was shown; send.send_due sends it
after the undo period, inside the send window, under the cap (decision 025). Bulk approval only
takes emails whose exact version the owner opened (POST /outreach/{id}/opened).
No `from __future__ import annotations`: FastAPI must resolve the local `DB` alias.
"""

import json
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ia import runner
from ia.core import audit, states
from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.models import (
    Batch,
    BatchItem,
    Claim,
    Company,
    Contact,
    EmailDraft,
    EmailEvent,
    ManualOutreach,
    Opportunity,
    Outreach,
    utcnow,
)
from ia.outreach import (
    compose,
    contacts,
    gmail,
    manual,
    personal,
    queue,
    results,
    send,
    sync,
    window,
)
from ia.outreach.send import GmailLike

Kind = Literal["cold", "referral", "application", "speculative", "followup", "x_dm"]


class ContactOut(BaseModel):
    id: int
    name: str
    email: str | None
    role: str | None
    company_id: str | None
    company_name: str
    greet_as: str
    source: str
    source_url: str | None
    found_on: str | None
    relevance_note: str | None
    status: str
    sendable: bool
    last_sent_at: datetime | None


class ContactIn(BaseModel):
    name: str
    company: str
    source: str
    email: str | None = None
    role: str | None = None
    source_url: str | None = None
    found_on: str | None = None
    relevance_note: str | None = None


class CsvIn(BaseModel):
    csv_text: str


class ImportOut(BaseModel):
    added: list[str]
    skipped: list[str]
    failed: list[str]


class ContactStatusIn(BaseModel):
    status: Literal["active", "blacklisted"]


class QueueIn(BaseModel):
    contact_id: int
    kind: Literal["cold", "referral", "application", "speculative", "x_dm"]
    opportunity_id: int | None = None
    company_id: str | None = None
    override_reason: str | None = None
    variant_id: str | None = None  # resume to attach; default: the job's match or default_variant


class OutreachRow(BaseModel):
    id: int
    kind: Kind
    status: str
    company_id: str | None
    company_name: str
    opportunity_id: int | None
    role_title: str | None
    contact_id: int
    contact_name: str
    contact_email: str | None
    parent_id: int | None
    variant_id: str | None
    batch_id: str | None
    sent_at: datetime | None
    replied_at: datetime | None
    updated_at: datetime
    # set for emails waiting for approval or approved (DRAFTED / APPROVED)
    subject: str | None = None
    preview: str | None = None  # the first sentence
    content_hash: str | None = None  # the validated version (what bulk approve approves)
    opened: bool = False  # the owner opened this exact version on the dashboard
    send_label: str | None = None  # APPROVED: "sends 09:00" / "held: daily cap reached ..."
    last_error: str | None = None
    # not sent yet: other contact with this company in the last 7 days, any channel (warn only)
    dup_warnings: list[str] = []
    skip_reason: str | None = None
    reply_outcome: str | None = None
    thread_url: str | None = None  # the Gmail thread, once sent


SkipReason = Literal["wrong_domain", "weak_contact", "too_big", "contacted_elsewhere", "other"]
Outcome = Literal["interested", "call", "referred", "not_now", "rejected", "no_reply"]
Channel = Literal["linkedin", "x", "email"]


class SkipIn(BaseModel):
    reason: str = "skipped on the dashboard"
    skip_reason: SkipReason | None = None


class OutcomeIn(BaseModel):
    outcome: Outcome | None


class PreviewIn(BaseModel):
    subject: str
    sentences: list[dict[str, Any]]


class PreviewOut(BaseModel):
    errors: list[str]
    warnings: list[str]
    body: str
    words: int


class ManualIn(BaseModel):
    company: str
    person: str
    channel: Channel
    happened_on: date
    note: str | None = None


class ManualOut(BaseModel):
    id: int
    company_id: str | None
    company_name: str
    person: str
    channel: str
    happened_on: date
    note: str | None
    outcome: str | None
    dup_warnings: list[str] = []  # other contact with this company in the 7 days before


class FollowupDue(BaseModel):
    row: OutreachRow
    days: int
    due: bool
    followup_id: int | None
    followup_status: str | None
    due_in: int


class TimelineItem(BaseModel):
    at: datetime | date
    channel: str  # email | x | linkedin
    source: Literal["tool", "manual"]
    what: str
    status: str | None
    outreach_id: int | None = None
    manual_id: int | None = None
    outcome: str | None = None


class ChannelResult(BaseModel):
    channel: Literal["email", "linkedin", "x"]
    contacted: int  # first contacts only; follow-ups belong to the same conversation
    bounced: int
    replied: int
    rate: float | None  # replied / (contacted - bounced)
    median_days: float | None
    approx: int  # replies timed to when you tagged the outcome (manual entries)
    tool: int
    manual: int
    outcomes: dict[str, int]


class WeekResult(BaseModel):
    start: date
    email: int
    linkedin: int
    x: int
    replies: int


class ResultsOut(BaseModel):
    channels: list[ChannelResult]
    weeks: list[WeekResult]


class DiffOp(BaseModel):
    op: Literal["equal", "insert", "delete"]
    text: str


class EditDiffOut(BaseModel):
    before_version: int | None  # None: you wrote it (dictated), nothing to compare
    after_version: int
    after_origin: str
    subject: list[DiffOp]
    body: list[DiffOp]
    changed: int  # words added or removed
    example_saved: bool


class ExampleOut(BaseModel):
    file: str


class SearchHit(BaseModel):
    kind: Literal["company", "contact", "outreach"]
    label: str
    sub: str | None
    href: str
    # contacts only: lets Ctrl+K offer "Queue an email" (it asks for confirmation first)
    contact_id: int | None = None
    company_id: str | None = None
    company_name: str | None = None
    email: str | None = None
    sendable: bool = False  # active and has an address


class BulkItem(BaseModel):
    id: int
    content_hash: str


class BulkIn(BaseModel):
    items: list[BulkItem]


class BulkResult(BaseModel):
    id: int
    ok: bool
    message: str


class CitedClaim(BaseModel):
    id: str
    text: str


class SentenceOut(BaseModel):
    text: str
    kind: str
    claim_ids: list[str] = []
    claims: list[CitedClaim] = []
    jd_quote: str | None = None
    page_id: int | None = None
    page_quote: str | None = None
    new_paragraph: bool = False


class DraftOut(BaseModel):
    version: int
    origin: str
    subject: str
    sentences: list[SentenceOut]
    body: str
    errors: list[str]
    warnings: list[str]  # style only (decision 024); never blocks
    override_reason: str | None
    attachment_name: str | None
    attachment_sha256: str | None
    gmail_draft_id: str | None
    content_hash: str | None
    created_at: datetime


class ReviewOut(BaseModel):
    sender: str
    to: list[str]
    subject: str
    body: str
    attachments: list[dict[str, Any]]
    live_hash: str
    matches_validated: bool
    what_happens: str


class EventOut(BaseModel):
    kind: str
    at: datetime
    details: dict[str, Any] | None


class OutreachDetail(OutreachRow):
    contact: ContactOut
    draft: DraftOut | None
    review: ReviewOut | None
    review_error: str | None
    last_errors: list[str]
    events: list[EventOut]


class EditIn(BaseModel):
    subject: str
    sentences: list[dict[str, Any]]
    override_reason: str | None = None


class SendIn(BaseModel):
    content_hash: str


class ReasonIn(BaseModel):
    reason: str = "cancelled by owner"


class ResolveIn(BaseModel):
    sent: bool
    note: str = ""


class BatchOut(BaseModel):
    id: str
    task_type: str
    status: str
    items: int
    valid: int
    created_at: datetime
    command: str


class ActionOut(BaseModel):
    ok: bool
    message: str
    details: dict[str, Any] = {}


class Setup(BaseModel):
    owner_address: bool
    signature: bool
    gmail_client: bool
    gmail_connected: bool
    gmail_account: str | None


class Today(BaseModel):
    setup: Setup
    sent_today: int
    daily_cap: int
    awaiting_approval: list[OutreachRow]
    approved: list[OutreachRow]  # approved, not sent yet (Undo is possible)
    send_window: list[str]
    in_window: bool
    next_send: str | None  # label of the earliest approved email
    followups_due: list[FollowupDue]
    manual_recent: list[ManualOut]  # logged by hand, last 14 days
    needs_attention: list[OutreachRow]  # NEEDS_HUMAN_EDIT / NEEDS_MANUAL_CHECK
    queued: int
    pending_batches: list[BatchOut]
    replies: list[OutreachRow]  # replied in the last 14 days
    followups_open: list[OutreachRow]
    counts: dict[str, int]


class ActivityDay(BaseModel):
    day: date
    approved: int
    sent: int
    dms: int
    manual: int
    total: int


class WrappedRate(BaseModel):
    channel: str
    base: int  # contacted minus bounced, all time
    replied: int
    rate: float | None  # None = not enough data (sample-size guard)


class WrappedOut(BaseModel):
    start: date
    end: date
    is_current: bool
    contacted: dict[str, int]
    prev_contacted: dict[str, int]
    replies: int
    prev_replies: int
    approved: int
    followups: int
    days: list[ActivityDay]
    companies: list[str]
    companies_total: int
    streak: int
    longest: int
    total_replies: int
    enough: bool
    min_replies: int
    min_base: int
    rates: list[WrappedRate]


class Activity(BaseModel):
    """Outreach actions per local day (heatmap) and the streak of days with any."""

    timezone: str
    days: list[ActivityDay]  # oldest first; the last one is today
    current: int
    longest: int
    active_today: bool


class Pipeline(BaseModel):
    counts: dict[str, int]
    by_kind: dict[str, dict[str, int]]
    rows: list[OutreachRow]


def make_router(
    cfg: Config, gmail_factory: Callable[[httpx.Client], GmailLike] | None = None
) -> APIRouter:
    router = APIRouter(tags=["outreach"])
    factory = gmail_factory or (lambda http: gmail.Gmail(cfg, http))

    def db() -> Iterator[Session]:
        with session_scope(cfg) as s:
            yield s

    DB = Annotated[Session, Depends(db)]

    def owner_request(request: Request) -> None:
        ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise HTTPException(415, "owner actions require Content-Type: application/json")
        origin = request.headers.get("origin")
        if origin is not None and origin not in cfg.api.allowed_origins:
            raise HTTPException(403, f"origin {origin} not allowed")

    Owner = Depends(owner_request)

    def _contact(s: Session, c: Contact) -> ContactOut:
        return ContactOut(
            id=c.id, name=c.name, email=c.email, role=c.role, company_id=c.company_id,
            company_name=c.company_name, greet_as=c.greet_as, source=c.source,
            source_url=c.source_url, found_on=c.found_on, relevance_note=c.relevance_note,
            status=c.status, sendable=bool(c.email) and c.status == "active",
            last_sent_at=queue.last_sent_to(s, c.id),
        )  # fmt: skip

    def _row(s: Session, o: Outreach) -> OutreachRow:
        c = s.get(Contact, o.contact_id)
        opp_id = o.opportunity_id
        if o.kind == "followup" and o.parent_id:
            opp_id = s.get(Outreach, o.parent_id).opportunity_id  # type: ignore[union-attr]
        opp = s.get(Opportunity, opp_id) if opp_id else None
        row = OutreachRow(
            id=o.id, kind=o.kind, status=o.status, company_id=o.company_id,  # type: ignore[arg-type]
            company_name=o.company_name, opportunity_id=opp_id,
            role_title=opp.title if opp else "Open / any", contact_id=o.contact_id,
            contact_name=c.name if c else "?", contact_email=c.email if c else None,
            parent_id=o.parent_id, variant_id=o.variant_id, batch_id=o.batch_id,
            sent_at=o.sent_at, replied_at=o.replied_at, updated_at=o.updated_at,
        )  # fmt: skip
        row.skip_reason, row.reply_outcome = o.skip_reason, o.reply_outcome
        if o.status in queue.LIVE and o.status != "SENDING":
            row.dup_warnings = manual.recent_contacts(
                s, o.company_id, o.company_name, exclude=o.id,
                today=queue.local_day_start(cfg).date())  # fmt: skip
        if o.gmail_thread_id and o.sent_at:
            acct = _account()
            row.thread_url = ("https://mail.google.com/mail/"
                              + (f"?authuser={acct}" if acct else "") + f"#all/{o.gmail_thread_id}")
        errs = json.loads(o.last_errors_json or "[]")
        row.last_error = str(errs[0])[:300] if errs and o.status == "DRAFTED" else None
        if o.status in ("DRAFTED", "APPROVED"):
            d = compose.last_draft(s, o.id)
            if d is not None:
                sents = json.loads(d.sentences_json or "[]")
                row.subject, row.content_hash = d.subject, d.content_hash
                row.preview = sents[0]["text"] if sents else None
                row.opened = bool(d.content_hash) and send.was_opened(s, o.id, d.content_hash)
        if o.status == "APPROVED":
            a = send.current_approval(s, o.id)
            now = utcnow()
            if a is not None:
                why = send.hold_reason(cfg, s, a.approved_at, now, o.company_id)
                capped = why is not None and why.startswith("held: daily cap")
                row.send_label = why if capped else window.label(
                    window.eta(cfg, a.approved_at, now, window.zone(s, o.company_id)), now)
        return row

    def _draft(s: Session, d: EmailDraft) -> DraftOut:
        ids = {cid for x in json.loads(d.sentences_json) for cid in x.get("claim_ids", [])}
        texts = {c.id: c.text for c in s.scalars(select(Claim).where(Claim.id.in_(ids)))}
        sents = []
        for x in json.loads(d.sentences_json):
            sx = SentenceOut(**{k: v for k, v in x.items() if k in SentenceOut.model_fields})
            sx.claims = [CitedClaim(id=c, text=texts.get(c, "(unknown claim)"))
                         for c in sx.claim_ids]  # fmt: skip
            sents.append(sx)
        return DraftOut(
            version=d.version, origin=d.origin, subject=d.subject, sentences=sents, body=d.body,
            errors=json.loads(d.errors_json), warnings=compose.style_warnings(s, cfg, d),
            override_reason=d.override_reason,
            attachment_name=d.attachment_name, attachment_sha256=d.attachment_sha256,
            gmail_draft_id=d.gmail_draft_id, content_hash=d.content_hash, created_at=d.created_at,
        )  # fmt: skip

    def _batch(s: Session, b: Batch) -> BatchOut:
        valid = s.scalar(select(func.count()).where(BatchItem.batch_id == b.id,
                                                    BatchItem.status == "VALID")) or 0  # fmt: skip
        return BatchOut(id=b.id, task_type=b.task_type, status=b.status, items=b.item_count,
                        valid=valid, created_at=b.created_at,
                        command=f"process batch {b.id}")  # fmt: skip

    def _account() -> str | None:
        return (gmail.token_info(cfg) or {}).get("account")

    def _manual(s: Session, m: ManualOutreach) -> ManualOut:
        end = queue.as_utc(datetime.combine(m.happened_on, datetime.min.time())) + timedelta(days=1)
        warn = manual.recent_contacts(s, m.company_id, m.company_name, now=end,
                                      exclude_manual=m.id)  # fmt: skip
        return ManualOut(id=m.id, company_id=m.company_id, company_name=m.company_name,
                         person=m.person, channel=m.channel, happened_on=m.happened_on,
                         note=m.note, outcome=m.outcome, dup_warnings=warn)  # fmt: skip

    def _setup() -> Setup:
        info = gmail.token_info(cfg)
        return Setup(owner_address=bool(cfg.secrets().ia_owner_address),
                     signature=personal.load(cfg).ready,
                     gmail_client=gmail.client_path(cfg).exists(),
                     gmail_connected=info is not None,
                     gmail_account=(info or {}).get("account"))  # fmt: skip

    # ---------------------------------------------------------------- contacts

    @router.get("/contacts", response_model=list[ContactOut], operation_id="listContacts")
    def list_contacts(s: DB, company_id: str | None = None) -> list[ContactOut]:
        q = select(Contact).order_by(Contact.id.desc())
        if company_id:
            q = q.where(Contact.company_id == company_id)
        return [_contact(s, c) for c in s.scalars(q)]

    @router.post("/contacts", response_model=ContactOut, operation_id="addContact",
                 dependencies=[Owner])  # fmt: skip
    def add_contact(body: ContactIn, s: DB) -> ContactOut:
        try:
            c = contacts.add(s, name=body.name, company=body.company, source=body.source,
                             email=body.email, role=body.role, source_url=body.source_url,
                             found_on=body.found_on,
                             relevance_note=body.relevance_note)  # fmt: skip
        except contacts.ContactError as e:
            raise HTTPException(422, str(e)) from None
        return _contact(s, c)

    @router.post("/contacts/import", response_model=ImportOut, operation_id="importContacts",
                 dependencies=[Owner])  # fmt: skip
    def import_contacts(body: CsvIn, s: DB) -> ImportOut:
        tmp = cfg.data_dir / "imports" / f"upload-{utcnow():%Y%m%dT%H%M%S}.csv"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(body.csv_text, encoding="utf-8")
        rep = contacts.import_csv(s, tmp)
        return ImportOut(added=rep.added, skipped=rep.skipped, failed=rep.failed)

    @router.post("/contacts/{contact_id}/status", response_model=ContactOut,
                 operation_id="setContactStatus", dependencies=[Owner])  # fmt: skip
    def set_contact_status(contact_id: int, body: ContactStatusIn, s: DB) -> ContactOut:
        try:
            c = contacts.set_status(s, contact_id, body.status)
        except contacts.ContactError as e:
            raise HTTPException(404, str(e)) from None
        return _contact(s, c)

    # ---------------------------------------------------------------- outreach

    @router.get("/outreach", response_model=list[OutreachRow], operation_id="listOutreach")
    def list_outreach(s: DB, status: str | None = None) -> list[OutreachRow]:
        q = select(Outreach).order_by(Outreach.updated_at.desc())
        if status:
            q = q.where(Outreach.status == status)
        return [_row(s, o) for o in s.scalars(q)]

    @router.post("/outreach", response_model=OutreachRow, operation_id="queueOutreach",
                 dependencies=[Owner])  # fmt: skip
    def queue_outreach(body: QueueIn, s: DB) -> OutreachRow:
        try:
            o = queue.queue(s, cfg, contact_id=body.contact_id, kind=body.kind,
                            opportunity_id=body.opportunity_id, company_id=body.company_id,
                            override_reason=body.override_reason,
                            variant_id=body.variant_id)  # fmt: skip
        except queue.QueueError as e:
            raise HTTPException(422, str(e)) from None
        return _row(s, o)

    def _detail(s: Session, o: Outreach, with_review: bool) -> OutreachDetail:
        d = compose.last_draft(s, o.id)
        rv, rv_err = None, None
        if with_review and o.status in ("DRAFTED", "APPROVED"):
            try:
                with httpx.Client(timeout=30) as http:
                    r = send.review(cfg, factory(http), o.id)
                n = r.normalized
                rv = ReviewOut(
                    sender=r.sender, to=n["to"], subject=n["subject"], body=n["body"],
                    attachments=n["attachments"], live_hash=r.live_hash,
                    matches_validated=r.matches,
                    what_happens=f"This exact email is sent from {r.sender} to "
                    f"{', '.join(n['to'])}, with {len(n['attachments'])} attachment(s).",
                )  # fmt: skip
            except (send.SendError, gmail.GmailError) as e:
                rv_err = str(e)
        events = s.scalars(select(EmailEvent).where(EmailEvent.outreach_id == o.id)
                           .order_by(EmailEvent.at)).all()  # fmt: skip
        return OutreachDetail(
            **_row(s, o).model_dump(), contact=_contact(s, s.get(Contact, o.contact_id)),  # type: ignore[arg-type]
            draft=_draft(s, d) if d else None, review=rv, review_error=rv_err,
            last_errors=json.loads(o.last_errors_json or "[]"),
            events=[EventOut(kind=e.kind, at=e.at,
                             details=json.loads(e.details_json) if e.details_json else None)
                    for e in events],
        )  # fmt: skip

    def _get(s: Session, oid: int) -> Outreach:
        o = s.get(Outreach, oid)
        if o is None:
            raise HTTPException(404, f"no outreach {oid}")
        return o

    @router.get("/outreach/{outreach_id}", response_model=OutreachDetail,
                operation_id="getOutreach")  # fmt: skip
    def get_outreach(outreach_id: int, s: DB, review: bool = True) -> OutreachDetail:
        return _detail(s, _get(s, outreach_id), review)

    @router.post("/outreach/{outreach_id}/edit", response_model=OutreachDetail,
                 operation_id="editOutreach", dependencies=[Owner])  # fmt: skip
    def edit_outreach(outreach_id: int, body: EditIn, s: DB) -> OutreachDetail:
        try:
            compose.owner_edit(s, cfg, outreach_id, subject=body.subject,
                               sentences=body.sentences,
                               override_reason=body.override_reason)  # fmt: skip
        except (compose.ComposeError, states.InvalidTransition) as e:
            raise HTTPException(409, str(e)) from None
        s.flush()
        return _detail(s, _get(s, outreach_id), False)

    @router.get("/outreach/{outreach_id}/diff", response_model=EditDiffOut | None,
                operation_id="getOutreachDiff")  # fmt: skip
    def outreach_diff(outreach_id: int, s: DB) -> EditDiffOut | None:
        """What you changed from Claude's last version (null unless the latest is yours)."""
        from ia.outreach import edits

        _get(s, outreach_id)
        d = edits.diff(s, outreach_id)
        if d is None:
            return None
        return EditDiffOut(
            before_version=d.before.version if d.before else None,
            after_version=d.after.version, after_origin=d.after.origin,
            subject=[DiffOp(op=o.op, text=o.text) for o in d.subject],  # type: ignore[arg-type]
            body=[DiffOp(op=o.op, text=o.text) for o in d.body],  # type: ignore[arg-type]
            changed=d.changed, example_saved=edits.example_path(cfg, outreach_id).exists(),
        )  # fmt: skip

    @router.post("/outreach/{outreach_id}/style-example", response_model=ExampleOut,
                 operation_id="saveStyleExample", dependencies=[Owner])  # fmt: skip
    def save_style_example(outreach_id: int, s: DB) -> ExampleOut:
        """Copy your edited email into config/style_examples/ (gitignored). Future composition
        batches read it for voice only; facts still come from confirmed claims."""
        from ia.outreach import edits

        _get(s, outreach_id)
        try:
            p = edits.save_example(s, cfg, outreach_id)
        except edits.EditsError as e:
            raise HTTPException(409, str(e)) from None
        audit.record(s, actor="owner", action="style_example_saved", entity_type="outreach",
                     entity_id=str(outreach_id), details={"file": p.name})  # fmt: skip
        return ExampleOut(file=f"config/style_examples/{p.name}")

    @router.post("/outreach/{outreach_id}/reset", response_model=OutreachRow,
                 operation_id="resetOutreachDraft", dependencies=[Owner])  # fmt: skip
    def reset_draft(outreach_id: int, s: DB) -> OutreachRow:
        """Rewrite the Gmail draft from the validated version (after an edit in Gmail)."""
        o = _get(s, outreach_id)
        try:
            states.transition(s, "outreach", o, str(o.id), "READY", actor="owner",
                              details={"reset": True})  # fmt: skip
        except states.InvalidTransition as e:
            raise HTTPException(409, str(e)) from None
        return _row(s, o)

    @router.post("/outreach/{outreach_id}/cancel", response_model=OutreachRow,
                 operation_id="cancelOutreach", dependencies=[Owner])  # fmt: skip
    def cancel_outreach(outreach_id: int, body: SkipIn, s: DB) -> OutreachRow:
        """Cancel (skip) an unsent email; the skip reason is kept for ranking."""
        try:
            o = queue.cancel(s, outreach_id, body.reason, body.skip_reason)
        except queue.QueueError as e:
            raise HTTPException(409, str(e)) from None
        return _row(s, o)

    @router.post("/outreach/{outreach_id}/outcome", response_model=OutreachRow,
                 operation_id="setReplyOutcome", dependencies=[Owner])  # fmt: skip
    def set_reply_outcome(outreach_id: int, body: OutcomeIn, s: DB) -> OutreachRow:
        try:
            o = manual.set_reply_outcome(s, outreach_id, body.outcome)
        except manual.ManualError as e:
            raise HTTPException(404, str(e)) from None
        return _row(s, o)

    @router.post("/outreach/{outreach_id}/preview", response_model=PreviewOut,
                 operation_id="previewEdit", dependencies=[Owner])  # fmt: skip
    def preview_edit(outreach_id: int, body: PreviewIn, s: DB) -> PreviewOut:
        """Validate an edit without saving it (live validation while typing)."""
        try:
            errors, warnings, text = compose.preview(s, cfg, outreach_id, subject=body.subject,
                                                     sentences=body.sentences)  # fmt: skip
        except compose.ComposeError as e:
            raise HTTPException(404, str(e)) from None
        words = sum(len(x.get("text", "").split()) for x in body.sentences)
        return PreviewOut(errors=errors, warnings=warnings, body=text, words=words)

    @router.get("/manual", response_model=list[ManualOut], operation_id="listManual")
    def list_manual(s: DB) -> list[ManualOut]:
        q = select(ManualOutreach).order_by(ManualOutreach.happened_on.desc(),
                                            ManualOutreach.id.desc())  # fmt: skip
        return [_manual(s, m) for m in s.scalars(q)]

    @router.post("/manual", response_model=ManualOut, operation_id="logManual",
                 dependencies=[Owner])  # fmt: skip
    def log_manual(body: ManualIn, s: DB) -> ManualOut:
        """Record outreach you did yourself (LinkedIn, X, your own email). Sends nothing."""
        try:
            m = manual.log(s, company=body.company, person=body.person, channel=body.channel,
                           happened_on=body.happened_on, note=body.note)  # fmt: skip
        except manual.ManualError as e:
            raise HTTPException(422, str(e)) from None
        return _manual(s, m)

    @router.post("/manual/{manual_id}/outcome", response_model=ManualOut,
                 operation_id="setManualOutcome", dependencies=[Owner])  # fmt: skip
    def set_manual_outcome(manual_id: int, body: OutcomeIn, s: DB) -> ManualOut:
        try:
            return _manual(s, manual.set_manual_outcome(s, manual_id, body.outcome))
        except manual.ManualError as e:
            raise HTTPException(404, str(e)) from None

    @router.get("/companies/{company_id}/timeline", response_model=list[TimelineItem],
                operation_id="companyTimeline")  # fmt: skip
    def company_timeline(company_id: str, s: DB) -> list[TimelineItem]:
        """Every contact with one company, newest first: emails and DMs from the tool, and
        outreach you logged by hand."""
        items: list[TimelineItem] = []
        for o in s.scalars(select(Outreach).where(Outreach.company_id == company_id)):
            c = s.get(Contact, o.contact_id)
            items.append(TimelineItem(
                at=o.replied_at or o.sent_at or o.updated_at,
                channel="x" if o.kind == "x_dm" else "email",
                source="tool", what=f"{o.kind} to {c.name if c else '?'}", status=o.status,
                outreach_id=o.id, outcome=o.reply_outcome))  # fmt: skip
        for m in s.scalars(select(ManualOutreach).where(ManualOutreach.company_id == company_id)):
            items.append(TimelineItem(at=m.happened_on, channel=m.channel, source="manual",
                                      what=f"to {m.person}" + (f": {m.note}" if m.note else ""),
                                      status=None, manual_id=m.id, outcome=m.outcome))  # fmt: skip

        def key(i: TimelineItem) -> datetime:
            if isinstance(i.at, datetime):
                return queue.as_utc(i.at)
            return queue.as_utc(datetime.combine(i.at, datetime.min.time()))

        return sorted(items, key=key, reverse=True)

    @router.get("/results", response_model=ResultsOut, operation_id="getResults")
    def get_results(s: DB, weeks: int = 12) -> ResultsOut:
        """Reply rate and time to reply per channel, and contacts per week (decision 027)."""
        r = results.compute(s, today=queue.local_day_start(cfg).date(),
                            weeks=max(1, min(weeks, 52)))  # fmt: skip
        return ResultsOut(
            channels=[ChannelResult(channel=c.channel, contacted=c.contacted, bounced=c.bounced,
                                    replied=c.replied, rate=c.rate, median_days=c.median_days,
                                    approx=c.approx, tool=c.tool, manual=c.manual,
                                    outcomes=c.outcomes) for c in r.channels],
            weeks=[WeekResult(start=w.start, replies=w.replies, **w.counts) for w in r.weeks],
        )  # fmt: skip

    @router.get("/search", response_model=list[SearchHit], operation_id="search")
    def search(s: DB, q: str = "", limit: int = 8) -> list[SearchHit]:
        """Ctrl+K: companies, contacts and outreach whose name, email or #id matches."""
        q = q.strip()
        if not q:
            return []
        n, like = max(1, min(limit, 20)), f"%{q}%"
        hits: list[SearchHit] = []
        if q.lstrip("#").isdigit() and (o := s.get(Outreach, int(q.lstrip("#")))):
            hits.append(SearchHit(kind="outreach", label=f"#{o.id} {o.company_name}",
                                  sub=f"{o.kind} · {o.status}",
                                  href=f"/outreach/{o.id}"))  # fmt: skip
        cos = s.scalars(select(Company).where((Company.name.ilike(like)) | (Company.id.ilike(like)))
                        .order_by(func.length(Company.name)).limit(n))  # fmt: skip
        hits += [SearchHit(kind="company", label=c.name, sub=c.id, href=f"/companies/{c.id}")
                 for c in cos]  # fmt: skip
        cts = s.scalars(select(Contact).where(Contact.name.ilike(like) | Contact.email.ilike(like))
                        .order_by(Contact.id.desc()).limit(n))  # fmt: skip
        hits += [SearchHit(kind="contact", label=c.name,
                           sub=" · ".join(x for x in (c.company_name, c.email) if x),
                           href=f"/companies/{c.company_id}" if c.company_id else "/contacts",
                           contact_id=c.id, company_id=c.company_id, company_name=c.company_name,
                           email=c.email, sendable=bool(c.email) and c.status == "active")
                 for c in cts]  # fmt: skip
        return hits

    @router.post("/gmail/reconnect", response_model=ActionOut, operation_id="reconnectGmail",
                 dependencies=[Owner])  # fmt: skip
    def reconnect_gmail() -> ActionOut:
        """Opens Google's consent page in your browser (`ia gmail auth` in the background)."""
        pid = runner.reconnect_gmail(cfg)
        msg = "Google's consent page is opening in your browser. Finish there; it saves itself."
        return ActionOut(ok=True, message=msg, details={"pid": pid})

    @router.post("/outreach/export", response_model=ActionOut, operation_id="exportOutreach",
                 dependencies=[Owner])  # fmt: skip
    def export_outreach(s: DB) -> ActionOut:
        b, problems = compose.export(s, cfg)
        if b is None:
            return ActionOut(ok=False, message="nothing queued", details={"problems": problems})
        return ActionOut(ok=True, message=f"process batch {b.id}",
                         details={"batch": b.id, "items": b.item_count,
                                  "problems": problems})  # fmt: skip

    @router.post("/outreach/drafts", response_model=ActionOut, operation_id="pushDrafts",
                 dependencies=[Owner])  # fmt: skip
    def push_drafts() -> ActionOut:
        try:
            with httpx.Client(timeout=30) as http:
                out = send.push_drafts(cfg, factory(http))
        except (send.SendError, gmail.GmailError) as e:
            return ActionOut(ok=False, message=str(e))
        return ActionOut(ok=True, message=f"{len(out['drafted'])} Gmail draft(s) ready",
                         details=out)  # fmt: skip

    def _approve(outreach_id: int, content_hash: str) -> ActionOut:
        try:
            with httpx.Client(timeout=60) as http:
                label = send.approve(cfg, factory(http), outreach_id, content_hash,
                                     via="dashboard")  # fmt: skip
        except (send.SendError, gmail.GmailError) as e:
            raise HTTPException(409, str(e)) from None
        return ActionOut(ok=True, message=f"Approved · {label}")

    @router.post("/outreach/{outreach_id}/approve", response_model=ActionOut,
                 operation_id="approveOutreach", dependencies=[Owner])  # fmt: skip
    def approve_outreach(outreach_id: int, body: SendIn) -> ActionOut:
        """Approve the exact hash the owner was shown. Sent later by send_due (Undo until then)."""
        return _approve(outreach_id, body.content_hash)

    @router.post("/outreach/{outreach_id}/send", response_model=ActionOut,
                 operation_id="approveAndSend", dependencies=[Owner])  # fmt: skip
    def approve_and_send(outreach_id: int, body: SendIn) -> ActionOut:
        """Kept for old clients: the same as /approve (one rule, decision 025)."""
        return _approve(outreach_id, body.content_hash)

    @router.post("/outreach/{outreach_id}/undo", response_model=ActionOut,
                 operation_id="undoApproval", dependencies=[Owner])  # fmt: skip
    def undo_approval(outreach_id: int) -> ActionOut:
        try:
            send.undo(cfg, outreach_id)
        except send.SendError as e:
            raise HTTPException(409, str(e)) from None
        return ActionOut(ok=True, message="Undone: back to waiting for approval. Nothing was sent.")

    @router.post("/outreach/{outreach_id}/opened", response_model=ActionOut,
                 operation_id="markOpened", dependencies=[Owner])  # fmt: skip
    def mark_opened(outreach_id: int, body: SendIn) -> ActionOut:
        """The owner has the full email open: this exact version may be bulk-approved."""
        try:
            send.opened(cfg, outreach_id, body.content_hash)
        except send.SendError as e:
            raise HTTPException(409, str(e)) from None
        return ActionOut(ok=True, message="opened")

    @router.post("/outreach/approve-bulk", response_model=list[BulkResult],
                 operation_id="approveBulk", dependencies=[Owner])  # fmt: skip
    def approve_bulk(body: BulkIn) -> list[BulkResult]:
        """Approve several emails at once: only versions the owner opened; each one is checked
        on its own (an error on one never stops the rest)."""
        out = []
        with httpx.Client(timeout=60) as http:
            gm = factory(http)
            for it in body.items:
                with session_scope(cfg) as s:
                    seen = send.was_opened(s, it.id, it.content_hash)
                if not seen:
                    msg = "open the email first (not approved)"
                    out.append(BulkResult(id=it.id, ok=False, message=msg))
                    continue
                try:
                    label = send.approve(cfg, gm, it.id, it.content_hash, via="dashboard-bulk")
                    out.append(BulkResult(id=it.id, ok=True, message=f"Approved · {label}"))
                except (send.SendError, gmail.GmailError) as e:
                    out.append(BulkResult(id=it.id, ok=False, message=str(e)))
        return out

    @router.post("/outreach/{outreach_id}/resolve", response_model=ActionOut,
                 operation_id="resolveOutreach", dependencies=[Owner])  # fmt: skip
    def resolve(outreach_id: int, body: ResolveIn) -> ActionOut:
        try:
            st = send.resolve_manual(cfg, outreach_id, sent=body.sent, note=body.note)
        except send.SendError as e:
            raise HTTPException(409, str(e)) from None
        return ActionOut(ok=True, message=st)

    @router.post("/sync", response_model=ActionOut, operation_id="syncGmail",
                 dependencies=[Owner])  # fmt: skip
    def sync_gmail() -> ActionOut:
        try:
            with httpx.Client(timeout=30) as http:
                rep = sync.sync(cfg, factory(http))
        except (send.SendError, gmail.GmailError, states.InvalidTransition) as e:
            return ActionOut(ok=False, message=str(e))
        d = rep.__dict__
        return ActionOut(ok=not rep.errors,
                         message=", ".join(f"{len(v)} {k}" for k, v in d.items() if v) or
                         "nothing new", details=d)  # fmt: skip

    # ---------------------------------------------------------------- views

    def _pending_batches(s: Session) -> list[BatchOut]:
        q = select(Batch).where(Batch.status.in_(("EXPORTED", "PARTIAL")))
        return [_batch(s, b) for b in s.scalars(q.order_by(Batch.created_at))]

    @router.get("/batches", response_model=list[BatchOut], operation_id="listBatches")
    def list_batches(s: DB) -> list[BatchOut]:
        return [_batch(s, b) for b in s.scalars(select(Batch).order_by(Batch.created_at.desc()))]

    @router.get("/today", response_model=Today, operation_id="getToday")
    def today(s: DB) -> Today:
        def rows(*st: str) -> list[OutreachRow]:
            q = select(Outreach).where(Outreach.status.in_(st)).order_by(Outreach.updated_at)
            return [_row(s, o) for o in s.scalars(q)]

        since = utcnow() - timedelta(days=14)
        replies = [
            r for r in rows("REPLIED") if r.replied_at and queue.as_utc(r.replied_at) >= since
        ]
        fups = [_row(s, o) for o in s.scalars(select(Outreach).where(
            Outreach.kind == "followup", Outreach.status.in_(sync.FOLLOWUP_OPEN)))]  # fmt: skip
        return Today(
            setup=_setup(), sent_today=queue.sent_today(s, cfg), daily_cap=cfg.outreach.daily_cap,
            awaiting_approval=[r for r in rows("DRAFTED") if r.kind != "x_dm"],
            approved=(appr := rows("APPROVED")), send_window=list(window.bounds(cfg)),
            in_window=window.in_window(cfg, utcnow()),
            next_send=appr[0].send_label if appr else None,
            followups_due=[FollowupDue(row=_row(s, o), days=d.days, due=d.due,
                                       followup_id=d.followup_id,
                                       followup_status=d.followup_status, due_in=d.due_in)
                           for d in manual.followups_due(s, cfg)
                           if (o := s.get(Outreach, d.outreach_id)) is not None],  # fmt: skip
            manual_recent=[_manual(s, m) for m in s.scalars(
                select(ManualOutreach)
                .where(ManualOutreach.happened_on >= (utcnow() - timedelta(days=14)).date())
                .order_by(ManualOutreach.happened_on.desc()))],  # fmt: skip
            needs_attention=rows("NEEDS_HUMAN_EDIT", "NEEDS_MANUAL_CHECK", "SENDING", "READY"),
            queued=len(rows("QUEUED")), pending_batches=_pending_batches(s), replies=replies,
            followups_open=fups, counts=compose.counts(s),
        )  # fmt: skip

    @router.get("/activity", response_model=Activity, operation_id="getActivity")
    def get_activity(s: DB, weeks: int = 26) -> Activity:
        from ia.outreach import activity

        weeks = max(1, min(weeks, 53))
        today = datetime.now(activity.tz(cfg)).date()
        rows = activity.days(s, cfg, today=today, n=weeks * 7)
        cur, longest, active = activity.streak(rows)
        days = [
            ActivityDay(day=r.day, approved=r.approved, sent=r.sent, dms=r.dms,
                        manual=r.manual, total=r.total)
            for r in rows
        ]  # fmt: skip
        return Activity(timezone=cfg.outreach.timezone, days=days, current=cur, longest=longest,
                        active_today=active)  # fmt: skip

    @router.get("/wrapped", response_model=WrappedOut, operation_id="getWrapped")
    def get_wrapped(s: DB, week: date | None = None) -> WrappedOut:
        """One week (Monday to Sunday) that contains `week`; default this week. Same counting
        rules as /results; reply rates only above the sample-size guard."""
        from ia.outreach import wrapped

        w = wrapped.compute(s, cfg, day=week)
        return WrappedOut(
            start=w.start, end=w.end, is_current=w.is_current, contacted=w.contacted,
            prev_contacted=w.prev_contacted, replies=w.replies, prev_replies=w.prev_replies,
            approved=w.approved, followups=w.followups,
            days=[ActivityDay(day=d.day, approved=d.approved, sent=d.sent, dms=d.dms,
                              manual=d.manual, total=d.total) for d in w.days],
            companies=w.companies, companies_total=w.companies_total, streak=w.streak,
            longest=w.longest, total_replies=w.total_replies, enough=w.enough,
            min_replies=wrapped.MIN_REPLIES, min_base=wrapped.MIN_BASE,
            rates=[WrappedRate(channel=r.channel, base=r.base, replied=r.replied, rate=r.rate)
                   for r in w.rates],
        )  # fmt: skip

    @router.get("/pipeline", response_model=Pipeline, operation_id="getPipeline")
    def pipeline(s: DB) -> Pipeline:
        rs = [_row(s, o) for o in s.scalars(select(Outreach).order_by(Outreach.updated_at.desc()))]
        by_kind: dict[str, dict[str, int]] = {}
        for r in rs:
            by_kind.setdefault(r.kind, {}).setdefault(r.status, 0)
            by_kind[r.kind][r.status] += 1
        return Pipeline(counts=compose.counts(s), by_kind=by_kind, rows=rs)

    return router
