"""Composition through Claude Code batches only (PERSONAL data, never a free API).

  export       QUEUED outreach -> one `email_compose` batch (<= batch size) -> AWAITING_AI.
               A row that failed once before carries `revision` (its output and errors).
  import hooks valid row   -> a draft version (origin claude_batch) -> READY
               invalid row -> a draft version with its errors; second failure -> NEEDS_HUMAN_EDIT
               batch cancelled -> its AWAITING_AI rows go back to QUEUED
  owner edit   subject/sentences edited in the dashboard, re-validated against the SAME trusted
               task input; failing edits need a typed override reason (audited) to go on.

The body is rendered by the app: "Hi <greet_as>," + sentences (paragraphs) + the owner's
signature from data/candidate/outreach.toml. Only the sentences come from the batch.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ia.core import audit, states
from ia.core.ai import claude_batch
from ia.core.ai.schemas import (
    ComposeClaim,
    ComposePage,
    ComposeXPost,
    EmailComposeInput,
    EmailComposeOutput,
    EmailSentence,
    PreviousEmail,
    Revision,
)
from ia.core.config import Config
from ia.core.hashing import sha256_hex
from ia.core.models import (
    Batch,
    BatchItem,
    Claim,
    ClaimCaveat,
    ClaimSkill,
    CompanyPage,
    Contact,
    EmailDraft,
    MatchAssessment,
    Opportunity,
    Outreach,
    Project,
    ResumeVariant,
    ResumeVersion,
    XPost,
    utcnow,
)
from ia.outreach import defaults, personal, style, validate

PAGE_CHARS = 6000  # per page; quotes must come from the text given in the task
MAX_PAGES = 3
MIN_PAGE_CHARS = 300  # a shorter home page is a menu or an empty shell
RECENT = 10  # earlier emails a new one must not repeat


class ComposeError(Exception):
    pass


# ------------------------------------------------------------------------- task input


def _claims(session: Session, top: set[str]) -> list[ComposeClaim]:
    projects = {p.id: p for p in session.scalars(select(Project))}
    caveat_of: dict[str, list[str]] = {}
    caveats: dict[str, list[str]] = {}
    for cc in session.scalars(select(ClaimCaveat)):
        caveat_of.setdefault(cc.caveat_id, []).append(cc.target_id)
        caveats.setdefault(cc.target_id, []).append(cc.caveat_id)
    skills: dict[str, list[str]] = {}
    for cs in session.scalars(select(ClaimSkill)):
        skills.setdefault(cs.claim_id, []).append(cs.skill)
    out = []
    q = select(Claim).where(Claim.status == "CONFIRMED").order_by(Claim.id)
    for c in session.scalars(q):
        if c.qualifier == "historical":
            continue  # historical claims are never used in outreach
        p = projects.get(c.project_id or "")
        out.append(ComposeClaim(
            id=c.id, text=c.text, kind=c.kind, project=p.name if p else None,
            project_status=p.status if p else None,  # type: ignore[arg-type]
            qualifier="in_progress" if c.qualifier == "in_progress" else None,
            skills=sorted(skills.get(c.id, [])), caveat_of=sorted(caveat_of.get(c.id, [])),
            caveats=sorted(caveats.get(c.id, [])), suggested=c.id in top,
            repo_url=repo_url(p.repo if p else None),
        ))  # fmt: skip
    return out


def repo_url(repo: str | None) -> str | None:
    """projects.yaml `repo: owner/name` -> the only URL a `link` sentence may contain."""
    return f"https://github.com/{repo}" if repo else None


def _taxonomy(cfg: Config) -> dict[str, list[str]]:
    import yaml

    p = cfg.config_dir / "skills.yaml"
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}
    return {str(k): [str(a) for a in v] for k, v in (raw or {}).items()}


def last_draft(session: Session, outreach_id: int) -> EmailDraft | None:
    return session.scalar(
        select(EmailDraft).where(EmailDraft.outreach_id == outreach_id)
        .order_by(EmailDraft.version.desc()).limit(1)
    )  # fmt: skip


def recent_sentences(session: Session, o: Outreach) -> list[list[str]]:
    """The non-link sentences of the RECENT emails before `o` (first emails are compared with
    first emails, follow-ups with follow-ups). None for speculative emails: their shape is fixed
    (decision 038), so repeating is expected. Earlier ids only: rows of one batch are compared
    with each other, and an email's warnings don't change when later ones are written."""
    if o.kind == "speculative":
        return []
    kinds = defaults.FIRST_KINDS if o.kind in defaults.FIRST_KINDS else (o.kind,)
    latest = select(func.max(EmailDraft.id)).group_by(EmailDraft.outreach_id)
    rows = session.scalars(
        select(EmailDraft).join(Outreach, Outreach.id == EmailDraft.outreach_id)
        .where(Outreach.id < o.id, Outreach.kind.in_(kinds), Outreach.status != "CANCELLED",
               EmailDraft.id.in_(latest))
        .order_by(Outreach.id.desc()).limit(RECENT)
    )  # fmt: skip
    return [[str(s.get("text", "")) for s in json.loads(d.sentences_json)
             if s.get("kind") != "link"] for d in rows]  # fmt: skip


def build_input(session: Session, cfg: Config, o: Outreach) -> EmailComposeInput:
    contact = session.get(Contact, o.contact_id)
    assert contact is not None
    top: set[str] = set()
    jd_text = role = None
    pages: list[ComposePage] = []
    previous = None
    if o.opportunity_id is not None:
        opp = session.get(Opportunity, o.opportunity_id)
        assert opp is not None
        role = opp.title
        jd = Path(opp.jd_path)
        jd_text = jd.read_text(encoding="utf-8") if jd.exists() else None
        if not jd_text:
            raise ComposeError(f"outreach {o.id}: the job's JD text is missing ({opp.jd_path})")
        m = session.get(MatchAssessment, opp.id)
        top = {t["claim_id"] for t in json.loads(m.top_claims_json)} if m else set()
    x_post = None
    if o.kind == "x_dm":
        xp = session.scalar(select(XPost).where(XPost.contact_id == contact.id)
                            .order_by(XPost.id.desc()).limit(1))  # fmt: skip
        if xp is None:
            raise ComposeError(f"outreach {o.id}: no pasted X post for this contact")
        x_post = ComposeXPost(post_id=xp.id, url=xp.url, handle=xp.handle, text=xp.text)
    if o.kind in ("speculative", "x_dm") and o.company_id:
        # A home or careers page (`generic`) still gives a speculative email something to name.
        usable = CompanyPage.status == "approved"
        if o.kind == "speculative":
            usable |= (CompanyPage.status == "generic") & (
                func.length(CompanyPage.text) >= MIN_PAGE_CHARS)  # fmt: skip
        rows = session.scalars(
            select(CompanyPage).where(CompanyPage.company_id == o.company_id, usable)
            # Posts first (the YC page holds the launch posts), then the newest pages.
            .order_by(CompanyPage.status,  # approved before generic
                      case((CompanyPage.kind.in_(("engineering", "blog")), 0),
                           (CompanyPage.url.contains("ycombinator.com/companies/"), 1),
                           else_=2),
                      CompanyPage.fetched_at.desc()).limit(MAX_PAGES)
        )  # fmt: skip
        pages = [ComposePage(page_id=p.id, url=p.url, text=p.text[:PAGE_CHARS]) for p in rows]
    if o.kind == "followup":
        parent = session.get(Outreach, o.parent_id)
        d = sent_draft(session, parent) if parent else None
        if parent is None or d is None or parent.sent_at is None:
            raise ComposeError(f"follow-up {o.id}: the original email is not recorded as sent")
        previous = PreviousEmail(subject=d.subject, body=d.body,
                                 sent_on=f"{parent.sent_at:%Y-%m-%d}")  # fmt: skip
        if parent.opportunity_id:
            role = session.get(Opportunity, parent.opportunity_id).title  # type: ignore[union-attr]
    revision = None
    if o.compose_attempts >= 1:
        d = last_draft(session, o.id)
        if d is not None and json.loads(d.errors_json):
            revision = Revision(
                previous_output={"subject": d.subject, "sentences": json.loads(d.sentences_json)},
                errors=json.loads(d.errors_json),
            )
    extra = defaults.for_input(session, cfg, o.kind, o.company_id, has_pages=bool(pages))
    if extra.get("shape") or extra.get("closing"):
        if resolve_attachment(session, cfg, o)[0] is None:
            raise ComposeError(f"outreach {o.id}: the email says the resume is attached, but no "
                               "resume PDF was found")  # fmt: skip
    return EmailComposeInput(
        kind=o.kind,  # type: ignore[arg-type]
        word_limit=cfg.outreach.word_limits.get(o.kind, 150),
        company=o.company_name,
        role_title=role,
        recipient_name=contact.name,
        recipient_role=contact.role,
        recipient_greeting=contact.greet_as,
        owner_note="\n".join(x for x in (
            contact.relevance_note,
            o.owner_notes and f"Owner's revision notes (from a REVISE reply): {o.owner_notes}",
        ) if x) or None,  # fmt: skip
        jd_text=jd_text,
        pages=pages,
        claims=_claims(session, top),
        previous_email=previous,
        x_post=x_post,
        **extra,
        recent_emails=[" ".join(m) for m in recent_sentences(session, o) if m],
        revision=revision,
        skills_taxonomy=_taxonomy(cfg),
        banned_phrases=validate.load_list(cfg.config_dir / "banned_phrases.txt"),
        comparison_terms=validate.load_list(cfg.config_dir / "comparison_terms.txt"),
    )


def sent_draft(session: Session, o: Outreach) -> EmailDraft | None:
    """The draft version that was sent (the one whose approval was consumed)."""
    from ia.core.models import Approval

    a = session.scalar(
        select(Approval).where(Approval.outreach_id == o.id, Approval.result == "sent")
        .order_by(Approval.id.desc()).limit(1)
    )  # fmt: skip
    return session.get(EmailDraft, a.draft_id) if a else last_draft(session, o.id)


def export(session: Session, cfg: Config) -> tuple[Batch | None, list[str]]:
    """Export QUEUED outreach as one batch. Returns (batch or None, problems)."""
    queued = session.scalars(
        select(Outreach).where(Outreach.status == "QUEUED").order_by(Outreach.id)
    ).all()
    inputs, rows, problems = [], [], []
    for o in queued:
        if len(rows) >= cfg.batch.size:
            break
        try:
            inputs.append(build_input(session, cfg, o))
            rows.append(o)
        except ComposeError as e:
            problems.append(str(e))
    if not rows:
        return None, problems
    batch = claude_batch.export_batch(session, cfg, "email_compose", inputs)
    for n, o in enumerate(rows, start=1):
        o.batch_id, o.task_id, o.updated_at = batch.id, f"T{n:03d}", utcnow()
        states.transition(session, "outreach", o, str(o.id), "AWAITING_AI", actor="system",
                          details={"batch": batch.id})  # fmt: skip
    return batch, problems


# ------------------------------------------------------------------------- rendering


def render_body(greet_as: str, sentences: list[EmailSentence], signature: str | None,
                kind: str | None = None) -> str:  # fmt: skip
    if kind == "x_dm":  # one line, no signature: pasted into X by the owner
        return f"Hey {greet_as}, " + " ".join(s.text.strip() for s in sentences)
    if kind == "speculative" and not greet_as.endswith(" team"):  # one person (decision 038)
        greet_as = re.split(r",| and ", greet_as)[0]
    paras: list[list[str]] = []
    for s in sentences:
        if s.new_paragraph or not paras:
            paras.append([])
        paras[-1].append(s.text.strip())
    body = f"Hi {greet_as},\n\n" + "\n\n".join(
        "".join(("\n" if x.startswith("- ") else " ") + x for x in p).strip() for p in paras)
    if signature:
        body += "\n\n" + signature.strip("\n")
    return body + "\n"


def resolve_attachment(
    session: Session, cfg: Config, o: Outreach
) -> tuple[Path | None, str, str | None]:
    """(PDF, file name shown, variant id): the recommended variant's PDF, the owner's own PDF
    if listed, else the latest good Tectonic compile. Follow-ups carry no attachment."""
    me = personal.load(cfg)
    if o.kind in ("followup", "x_dm"):
        return None, me.attachment_name, None
    vid = o.variant_id or me.default_variant
    if vid is None:
        vid = session.scalar(select(ResumeVariant.id).order_by(ResumeVariant.id).limit(1))
    if vid is None:
        return None, me.attachment_name, None
    v = session.get(ResumeVariant, vid)
    if v and v.owner_pdf:
        p = cfg.resumes_dir / v.owner_pdf
        if p.exists():
            return p, me.attachment_name, vid
    rv = session.scalar(
        select(ResumeVersion).where(ResumeVersion.variant_id == vid, ResumeVersion.compile_ok)
        .order_by(ResumeVersion.id.desc()).limit(1)
    )  # fmt: skip
    if rv and rv.pdf_path and Path(rv.pdf_path).exists():
        return Path(rv.pdf_path), me.attachment_name, vid
    return None, me.attachment_name, vid


def _store_draft(session: Session, cfg: Config, o: Outreach, *, origin: str, subject: str,
                 sentences: list[dict], errors: list[str],
                 override: str | None = None) -> EmailDraft:  # fmt: skip
    contact = session.get(Contact, o.contact_id)
    assert contact is not None
    prev = last_draft(session, o.id)
    try:
        parsed = [EmailSentence.model_validate(s) for s in sentences]
    except ValidationError:
        parsed = []
    body = render_body(contact.greet_as, parsed, personal.load(cfg).signature, o.kind)
    att, att_name, vid = resolve_attachment(session, cfg, o)
    if o.kind not in ("followup", "x_dm") and o.variant_id is None:
        o.variant_id = vid
    d = EmailDraft(
        outreach_id=o.id, version=(prev.version + 1) if prev else 1, origin=origin,
        subject=subject, sentences_json=json.dumps(sentences, ensure_ascii=False), body=body,
        errors_json=json.dumps(errors), override_reason=override,
        attachment_path=str(att) if att else None, attachment_name=att_name if att else None,
        attachment_sha256=sha256_hex(att.read_bytes()) if att else None,
        gmail_draft_id=prev.gmail_draft_id if prev else None,
    )  # fmt: skip
    session.add(d)
    session.flush()
    return d


def _outreach_for(session: Session, item: BatchItem) -> Outreach | None:
    return session.scalar(
        select(Outreach).where(Outreach.batch_id == item.batch_id, Outreach.task_id == item.task_id)
    )


def style_warnings(session: Session, cfg: Config, d: EmailDraft) -> list[str]:
    o = session.get(Outreach, d.outreach_id)
    assert o is not None
    return style.warnings(d.subject, json.loads(d.sentences_json), _taxonomy(cfg),
                          recent_sentences(session, o))  # fmt: skip


def style_gate(session: Session, cfg: Config, item: BatchItem, raw: object) -> list[str]:
    """Warnings that send a first attempt back for its one rewrite; [] after that. Takes the raw
    output, so a row that fails validation hears about style in the same round."""
    o = _outreach_for(session, item)
    if o is None or o.status != "AWAITING_AI" or o.compose_attempts or not isinstance(raw, dict):
        return []
    sents = raw.get("sentences")
    sents = [s for s in sents if isinstance(s, dict)] if isinstance(sents, list) else []
    found = style.warnings(str(raw.get("subject", "")), sents, _taxonomy(cfg),
                           recent_sentences(session, o))  # fmt: skip
    return [style.PREFIX + w for w in found]


def on_valid(session: Session, cfg: Config, item: BatchItem, output: object) -> None:
    o = _outreach_for(session, item)
    if o is None or o.status != "AWAITING_AI":
        return
    assert isinstance(output, EmailComposeOutput)
    o.compose_attempts += 1
    _store_draft(session, cfg, o, origin="claude_batch", subject=output.subject,
                 sentences=[s.model_dump() for s in output.sentences], errors=[])  # fmt: skip
    o.last_errors_json, o.updated_at = None, utcnow()
    states.transition(session, "outreach", o, str(o.id), "READY", actor="claude_batch")


def on_invalid(
    session: Session, cfg: Config, item: BatchItem, raw: object, errors: list[str]
) -> None:
    o = _outreach_for(session, item)
    if o is None or o.status != "AWAITING_AI":
        return
    o.compose_attempts += 1
    o.last_errors_json, o.updated_at = json.dumps(errors), utcnow()
    first = last_draft(session, o.id)
    if isinstance(raw, dict):
        sents = raw.get("sentences") if isinstance(raw.get("sentences"), list) else []
        _store_draft(session, cfg, o, origin="claude_batch", subject=str(raw.get("subject", "")),
                     sentences=[s for s in sents if isinstance(s, dict)],
                     errors=errors or ["invalid output"])  # fmt: skip
    if item.status == "NEEDS_HUMAN_EDIT" or o.compose_attempts >= 2:
        errs = json.loads(first.errors_json) if first else []
        if first and errs and all(e.startswith(style.PREFIX) for e in errs):
            # The rewrite broke a hard rule; the first version only had style warnings. Keep it.
            _store_draft(session, cfg, o, origin="claude_batch", subject=first.subject,
                         sentences=json.loads(first.sentences_json), errors=[])  # fmt: skip
            o.last_errors_json = None
            states.transition(session, "outreach", o, str(o.id), "READY", actor="claude_batch",
                              details={"kept": "version before the failed rewrite"})  # fmt: skip
            return
        states.transition(session, "outreach", o, str(o.id), "NEEDS_HUMAN_EDIT",
                          actor="claude_batch", details={"errors": errors[:10]})  # fmt: skip


def on_batch_cancelled(session: Session, batch_id: str) -> None:
    for o in session.scalars(
        select(Outreach).where(Outreach.batch_id == batch_id, Outreach.status == "AWAITING_AI")
    ):
        states.transition(session, "outreach", o, str(o.id), "QUEUED", actor="owner",
                          details={"batch_cancelled": batch_id})  # fmt: skip


# ------------------------------------------------------------------------- owner edits


def trusted_input(session: Session, o: Outreach) -> EmailComposeInput:
    item = session.scalar(
        select(BatchItem).where(BatchItem.batch_id == o.batch_id, BatchItem.task_id == o.task_id)
    )
    if item is None:
        raise ComposeError(f"outreach {o.id} has no batch task input to validate against")
    inp = EmailComposeInput.model_validate_json(item.input_json)
    # Claims come from the ledger as it is NOW (decision 017): a claim that went STALE or was
    # rejected since export can't be cited, and one confirmed since can. JD/pages stay as exported.
    inp.claims = _claims(session, {c.id for c in inp.claims if c.suggested})
    return inp


def uncitable(session: Session, d: EmailDraft) -> list[str]:
    """Claim IDs this draft cites that are no longer CONFIRMED (or no longer exist)."""
    ids = {cid for x in json.loads(d.sentences_json) for cid in x.get("claim_ids", [])}
    ok = set(
        session.scalars(select(Claim.id).where(Claim.id.in_(ids), Claim.status == "CONFIRMED"))
    )
    return sorted(ids - ok)


EDITABLE = ("READY", "DRAFTED", "NEEDS_HUMAN_EDIT")


def owner_edit(
    session: Session,
    cfg: Config,
    outreach_id: int,
    *,
    subject: str,
    sentences: list[dict],
    override_reason: str | None = None,
) -> EmailDraft:
    """Re-validate an owner edit. Any edit voids earlier approvals (the hash changes, and
    send.py only accepts an approval for the current draft's hash)."""
    o = session.get(Outreach, outreach_id)
    if o is None:
        raise ComposeError(f"no outreach {outreach_id}")
    if o.status not in EDITABLE:
        raise ComposeError(f"outreach {o.id} is {o.status}; only {EDITABLE} can be edited")
    inp = trusted_input(session, o)
    try:
        out = EmailComposeOutput.model_validate({"subject": subject, "sentences": sentences})
        errors = validate.check(inp, out)
    except ValidationError as e:
        errors = [f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()]
    reason = (override_reason or "").strip() or None
    d = _store_draft(session, cfg, o, origin="owner_edit", subject=subject, sentences=sentences,
                     errors=errors, override=reason if errors else None)  # fmt: skip
    audit.record(session, actor="owner", action="draft_edit", entity_type="outreach",
                 entity_id=str(o.id), details={"version": d.version, "errors": errors[:10],
                                                "override": d.override_reason})  # fmt: skip
    target = "READY" if (not errors or reason) else "NEEDS_HUMAN_EDIT"
    if o.status != target:
        states.transition(session, "outreach", o, str(o.id), target, actor="owner",
                          details={"version": d.version})  # fmt: skip
    o.updated_at = utcnow()
    return d


def preview(session: Session, cfg: Config, outreach_id: int, *, subject: str,
            sentences: list[dict]) -> tuple[list[str], list[str], str]:  # fmt: skip
    """What owner_edit would store, without storing it: (errors, style warnings, body)."""
    o = session.get(Outreach, outreach_id)
    if o is None:
        raise ComposeError(f"no outreach {outreach_id}")
    contact = session.get(Contact, o.contact_id)
    assert contact is not None
    try:
        out = EmailComposeOutput.model_validate({"subject": subject, "sentences": sentences})
        errors = validate.check(trusted_input(session, o), out)
        parsed = list(out.sentences)
    except ValidationError as e:
        errors = [f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()]
        parsed = []
    body = render_body(contact.greet_as, parsed, personal.load(cfg).signature, o.kind)
    found = style.warnings(subject, sentences, _taxonomy(cfg), recent_sentences(session, o))
    return errors, found, body


DICTATED = "owner_dictated"  # EmailDraft.origin: the body is the owner's exact text


def dictate(session: Session, cfg: Config, outreach_id: int, *, subject: str, body: str,
            sentences: list[dict], reason: str) -> EmailDraft:  # fmt: skip
    """Store an email the owner wrote, word for word (no batch, no added greeting/signature).
    `sentences` maps its sentences to claims/quotes: each must appear verbatim in the body.
    Validator errors are stored and overridden with `reason`; the send still refuses any
    cited claim that isn't CONFIRMED."""
    o = session.get(Outreach, outreach_id)
    if o is None or o.status != "QUEUED":
        raise ComposeError(f"outreach {outreach_id} is not QUEUED")
    if not reason.strip():
        raise ComposeError("a dictated email needs an override reason")
    out = EmailComposeOutput.model_validate({"subject": subject, "sentences": sentences})
    missing = [x.text for x in out.sentences if x.text not in body]
    if missing:
        raise ComposeError(f"sentences not in the body: {missing}")
    errors = validate.check(build_input(session, cfg, o), out)
    d = _store_draft(session, cfg, o, origin=DICTATED, subject=subject, sentences=sentences,
                     errors=errors, override=reason.strip())  # fmt: skip
    d.body = body
    audit.record(session, actor="owner", action="draft_dictated", entity_type="outreach",
                 entity_id=str(o.id), details={"errors": errors, "override": reason})  # fmt: skip
    states.transition(session, "outreach", o, str(o.id), "READY", actor="owner",
                      details={"dictated": True})  # fmt: skip
    o.updated_at = utcnow()
    return d


def counts(session: Session) -> dict[str, int]:
    rows = session.execute(select(Outreach.status, func.count()).group_by(Outreach.status))
    return {status: n for status, n in rows}
