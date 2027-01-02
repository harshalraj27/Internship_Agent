"""From a scored job to an application the owner can approve. Runs inside `ia daily`.

    pick -> research -> questions -> resume batch -> build -> answers batch -> email -> READY

Every step looks at what is stored and does only what is missing, so a run that stops halfway is
continued by the next one and nothing is done twice. A step that cannot be done leaves a note and
the application still becomes READY (for example with the fixed resume instead of a tailored one).
The owner then approves one exact PDF, opens the form and clicks Submit.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ia.apply import answers, mail
from ia.core import states
from ia.core.ai import claude_batch
from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.hashing import sha256_hex
from ia.core.models import (
    Application,
    ApplicationAnswer,
    Batch,
    BatchItem,
    EligibilityResult,
    MatchAssessment,
    Opportunity,
    Outreach,
    utcnow,
)
from ia.opportunities import eligibility, roles, scoring
from ia.opportunities.scout import stored_text
from ia.outreach import compose, queue
from ia.profile import tailor

OPEN = ("PREPARING", "READY", "APPROVED")


class ApplyError(Exception):
    pass


def _set(session: Session, app: Application, status: str, actor: str, **details: Any) -> None:
    try:
        states.transition(session, "application", app, str(app.id), status, actor=actor,
                          details=details or None)  # fmt: skip
    except states.InvalidTransition as e:
        raise ApplyError(str(e)) from None
    app.updated_at = utcnow()


def note(app: Application, key: str, text: str | None) -> None:
    """One current note per step; None removes it."""
    notes = [n for n in json.loads(app.notes_json) if n["step"] != key]
    app.notes_json = json.dumps(notes + ([{"step": key, "text": text}] if text else []))


# --------------------------------------------------------------------------------- picking


# uncertain, but named by the posting itself
CONDITIONS = ("enrolment", "graduation_window", "graduation_inferred", "branch_only",
              "degree_level", "education_unclear")  # fmt: skip


STRONG = 75  # the dashboard's "Strong matches"


def holds(cfg: Config, o: Opportunity, m: MatchAssessment, el: EligibilityResult) -> list[
        tuple[str, str]]:  # fmt: skip
    """Every (rule, reason) that keeps a job from being prepared without the owner asking: an
    unknown that decides everything. The job stays in the list with its Prepare button. A
    shortlisted job is held back only by a condition its posting names, which the owner may not
    have seen when choosing it, or for being abroad with no visa offered (decision 039)."""
    unsure = {r["rule"] for r in json.loads(el.reasons_json) if r["verdict"] == "UNCERTAIN"}
    out = []
    if unsure.intersection(CONDITIONS):
        out.append(("condition", "the posting names a condition you may not meet"))
    home = roles.is_india(o.location) or roles.is_remote_unspecified(o.location)
    if not (cfg.apply.abroad or home or "visa_offered" in unsure):
        out.append(("abroad", "outside India, and the posting does not promise visa sponsorship"))
    if o.status == "SHORTLISTED":
        return out
    if m.score < cfg.apply.min_score:
        out.append(("min_score", f"scores {m.score:g}, below {cfg.apply.min_score:g}"))
    if el.is_research:
        out.append(("research", "a research internship (excluded in your preferences)"))
    if json.loads(m.dims_json).get("skill_overlap", {}).get("note") == scoring.NOT_READ:
        out.append(("not_read", "its description has not been read yet"))
    elif not json.loads(m.matched_json) and (json.loads(m.missing_json) or not home):
        # In India or remote, a posting that asks for no skill at all is not a mismatch.
        out.append(("no_skills", "no skill you have was found in the posting"))
    return out


def why_not(cfg: Config, o: Opportunity, m: MatchAssessment, el: EligibilityResult) -> str | None:
    return next((why for _, why in holds(cfg, o, m, el)), None)


def candidates(session: Session, cfg: Config) -> list[Opportunity]:
    """Jobs worth preparing, best first: the owner's shortlist, close deadlines, India, remote,
    then score and freshness. INELIGIBLE jobs and jobs without a description are left out, and
    so are jobs that `why_not` holds back."""
    today = queue.local_day_start(cfg).date()
    rows = session.execute(select(Opportunity, MatchAssessment, EligibilityResult).join(
        MatchAssessment, MatchAssessment.opportunity_id == Opportunity.id).join(
        EligibilityResult, EligibilityResult.opportunity_id == Opportunity.id).where(
        Opportunity.status.in_(("NEW", "SHORTLISTED")),
        EligibilityResult.verdict != "INELIGIBLE",
        Opportunity.id.not_in(select(Application.opportunity_id)))).all()  # fmt: skip
    keyed = []
    for o, m, el in rows:
        if not roles.is_target(o.role_family) or (o.deadline and o.deadline < today):
            continue
        if why_not(cfg, o, m, el):
            continue
        if not stored_text(o):
            continue
        close = o.deadline is not None and (o.deadline - today).days <= 10
        fresh = (o.posted_on or o.first_seen_at.date()).toordinal()
        keyed.append(((o.status != "SHORTLISTED", not close, not roles.is_india(o.location),
                       not roles.is_remote_unspecified(o.location), -m.score, -fresh), o))
    return [o for _, o in sorted(keyed, key=lambda x: x[0])]


def mix(near: list, abroad: list) -> list:
    """One job abroad after every three nearby; whichever is left over fills the rest."""
    out = []
    while near or abroad:
        out += near[:3] + abroad[:1]
        near, abroad = near[3:], abroad[1:]
    return out


def next_up(session: Session, cfg: Config) -> list[tuple[Opportunity, float, str]]:
    """(job, score, what to know) of every open job worth the owner's own application, best first:
    the shortlist, close deadlines and fit, with one job abroad after every three in India or
    remote (decision 041). Wider than `candidates`: a low score or an unread description is said,
    not hidden. A job abroad counts when shortlisted or a strong match, whether or not it speaks
    of visas. None may be ruled out, even probably."""
    today = queue.local_day_start(cfg).date()
    keyed = []
    for o, m, el in session.execute(select(Opportunity, MatchAssessment, EligibilityResult).join(
            MatchAssessment, MatchAssessment.opportunity_id == Opportunity.id).join(
            EligibilityResult, EligibilityResult.opportunity_id == Opportunity.id).where(
            Opportunity.status.in_(("NEW", "SHORTLISTED")),
            EligibilityResult.verdict != "INELIGIBLE",
            Opportunity.id.not_in(select(Application.opportunity_id)))):  # fmt: skip
        why = dict(holds(cfg, o, m, el))
        unsure = {r["rule"] for r in json.loads(el.reasons_json) if r["verdict"] == "UNCERTAIN"}
        home = roles.is_india(o.location) or roles.is_remote_unspecified(o.location)
        if not roles.is_target(o.role_family) or (o.deadline and o.deadline < today) or (
                why.keys() & {"condition", "no_skills"}) or eligibility.status(
                el.verdict, json.loads(el.reasons_json)) == "likely_ineligible" or not (
                home or o.status == "SHORTLISTED" or (m.score >= STRONG and not el.is_research
                                                      and "export_control" not in unsure)):
            continue
        close = o.deadline is not None and (o.deadline - today).days <= 10
        said = [text for on, text in (
            (utcnow() - queue.as_utc(o.first_seen_at) < timedelta(days=3), "newly found"),
            (roles.is_india(o.location), "in India"),
            (not home, "abroad, " + (
                "offers visa help, check it covers you" if "visa_offered" in unsure
                else "says nothing about visas" if "location" in unsure
                else "check what it says about visas")),
            ("research" in why, "research, which you usually skip"),
            (not stored_text(o), "description not read, open the posting")) if on]  # fmt: skip
        keyed.append(((not home, "research" in why, o.status != "SHORTLISTED", not close,
                       -m.score, o.id),
                      (o, m.score, "; ".join(said))))  # fmt: skip
    ranked = sorted(keyed, key=lambda k: k[0])
    return mix(*([x for k, x in ranked if k[0] is away] for away in (False, True)))


def start(session: Session, opp_id: int, *, actor: str) -> Application:
    opp = session.get(Opportunity, opp_id)
    if opp is None:
        raise ApplyError(f"no job {opp_id}")
    if opp.status == "CLOSED":
        raise ApplyError("this job is closed")
    app = session.scalar(select(Application).where(Application.opportunity_id == opp_id))
    m = session.get(MatchAssessment, opp_id)
    if app is None:
        app = mail.for_job(session, opp_id, m.variant_id if m else None)
        states.audit.record(session, actor=actor, action="application_start",
                            entity_type="application", entity_id=str(app.id),
                            after="PREPARING", details={"job": opp_id})  # fmt: skip
    elif app.status in ("SKIPPED", "EXPIRED"):
        _set(session, app, "PREPARING", actor)
    return app


# ------------------------------------------------------------------------------ the steps


def _item(session: Session, task: str, key: str, value: int) -> BatchItem | None:
    """The newest batch item of this task for this job or application."""
    q = (select(BatchItem).join(Batch, Batch.id == BatchItem.batch_id)
         .where(Batch.task_type == task, Batch.status != "CANCELLED",
                func.json_extract(BatchItem.input_json, f"$.{key}") == value)
         .order_by(BatchItem.id.desc()).limit(1))  # fmt: skip
    return session.scalar(q)


def fixed_resume(session: Session, cfg: Config, app: Application) -> Path | None:
    o = Outreach(kind="cold", variant_id=app.variant_id)  # not stored: reuses the email's rule
    return compose.resolve_attachment(session, cfg, o)[0]


def resume(session: Session, cfg: Config, app: Application) -> tuple[Path | None, str, list[str]]:
    """(the PDF to approve, "tailored" or "fixed", problems)."""
    if tailor._last(session, tailor.BUILT, app.opportunity_id) is not None:
        _, errs = tailor.problems(session, cfg, app.opportunity_id)
        if not errs:
            return tailor.folder(cfg, app.opportunity_id) / "draft.pdf", "tailored", []
        why = [f"tailored copy not usable: {e}" for e in errs]
    else:
        why = []
    pdf = fixed_resume(session, cfg, app)
    return pdf, "fixed", why if pdf else [*why, "no compiled resume (`ia resume compile`)"]


def _research(session: Session, cfg: Config, opp: Opportunity, http: httpx.Client,
              settings: dict[str, Any]) -> None:  # fmt: skip
    """Company pages and public contacts, each read at most once a month (cached)."""
    from ia.discovery import contacts_auto, enrich

    if not opp.company_id:
        return
    enrich.enrich(session, cfg, http, settings, only=[opp.company_id], limit=1)
    from datetime import timedelta

    from ia.core.models import DiscoveryFetch

    seen = session.scalar(select(DiscoveryFetch.id).where(
        DiscoveryFetch.source == "contacts", DiscoveryFetch.key == opp.company_id,
        DiscoveryFetch.fetched_at >= utcnow() - timedelta(days=30)).limit(1))  # fmt: skip
    if seen is None:
        contacts_auto.propose_due(session, cfg, settings, http, only=[opp.company_id])
    session.commit()


def _email(session: Session, cfg: Config, app: Application, opp: Opportunity,
           settings: dict[str, Any]) -> str | None:  # fmt: skip
    """Queue one email about this job, under every existing outreach rule. Returns a note."""
    from ia.discovery import snooze
    from ia.discovery.daily import good_contacts, room

    if app.outreach_id is not None:
        return None
    old = session.scalar(select(Outreach).where(
        Outreach.opportunity_id == opp.id).order_by(Outreach.id.desc()).limit(1))  # fmt: skip
    if old is not None:
        app.outreach_id = old.id
        return None
    if opp.company_id in snooze.ids(session, queue.local_day_start(cfg).date()):
        return "no email: you snoozed this company"
    people = good_contacts(session, cfg, opp.company_id, settings) if opp.company_id else []
    if not people:
        return "no email: no usable public contact"
    if room(session, cfg) <= 0:
        return "no email yet: the daily email limit is used up"
    try:
        o = queue.queue(session, cfg, contact_id=people[0].id, kind="cold",
                        opportunity_id=opp.id, variant_id=app.variant_id, actor="system")
    except queue.QueueError as e:
        return f"no email: {e}"
    app.outreach_id = o.id
    return None


@dataclass
class Report:
    started: list[str] = field(default_factory=list)
    ready: list[str] = field(default_factory=list)
    expired: list[str] = field(default_factory=list)
    batches: list[str] = field(default_factory=list)
    waiting: Counter = field(default_factory=Counter)
    errors: list[str] = field(default_factory=list)


def _name(opp: Opportunity) -> str:
    return f"{opp.company_name}, {opp.title}"


def advance(cfg: Config, http: httpx.Client | None = None, *,
            start_new: bool | None = None, only: int | None = None) -> Report:  # fmt: skip
    """Move every open application as far as it goes. New ones are started only with
    `[apply] enabled`, unless the caller says otherwise with `start_new`."""
    from ia.discovery import settings as dsettings

    if start_new is None:
        start_new = cfg.apply.enabled

    rep, st = Report(), dsettings.load(cfg)
    with session_scope(cfg) as s:
        _expire(s, cfg, rep)
        s.commit()
        if start_new and only is None:
            waiting = s.scalar(select(func.count()).where(Application.status.in_(OPEN))) or 0
            room = min(cfg.apply.per_day, cfg.apply.max_waiting - waiting)
            for o in candidates(s, cfg)[: max(0, room)]:
                start(s, o.id, actor="system")
                rep.started.append(_name(o))
        s.commit()
        if http is not None:
            _real_questions(s, cfg, http, only, rep)
            s.commit()
        q = select(Application.id).where(Application.status == "PREPARING")
        ids = list(s.scalars(q if only is None else q.where(Application.id == only)))
    for app_id in ids:
        try:
            _prepare(cfg, app_id, http, st, rep)
        except Exception as e:  # one application must not stop the others
            rep.errors.append(f"application {app_id}: {type(e).__name__}: {e}")
    with session_scope(cfg) as s:
        # An email that had to wait (daily limit, no contact yet) is tried again each run.
        for app, opp in s.execute(select(Application, Opportunity).join(
                Opportunity, Opportunity.id == Application.opportunity_id).where(
                Application.status.in_(("READY", "APPROVED")),
                Application.outreach_id.is_(None))).all():  # fmt: skip
            note(app, "email", _email(s, cfg, app, opp, st))
        _export(s, cfg, ids, rep)
        s.commit()
        for app_id in ids:
            _finish(s, cfg, app_id, rep)
    return rep


def _real_questions(session: Session, cfg: Config, http: httpx.Client, only: int | None,
                    rep: Report) -> None:  # fmt: skip
    """Applications that only have the usual questions, because the form could not be read then:
    read it now. A READY one with new texts to write goes back to PREPARING."""
    usual = {q.text for q in answers.USUAL}
    for app in session.scalars(select(Application).where(
            Application.status.in_(("PREPARING", "READY")))).all():  # fmt: skip
        have = set(session.scalars(select(ApplicationAnswer.question).where(
            ApplicationAnswer.application_id == app.id)))  # fmt: skip
        if have != usual or (only is not None and app.id != only):
            continue
        qs, _ = answers.questions_for(session, app, http)
        if qs is answers.USUAL:
            continue
        opp = session.get(Opportunity, app.opportunity_id)
        assert opp is not None
        try:
            answers.store(session, app, qs, answers.facts(cfg, app.variant_id or "", opp.location))
        except (answers.FactsError, answers.variants.VariantError, OSError) as e:
            rep.errors.append(f"application {app.id}: {e}")
            continue
        # The form asks its own version of these; only what the owner typed is kept.
        session.execute(delete(ApplicationAnswer).where(
            ApplicationAnswer.application_id == app.id,
            ApplicationAnswer.question.in_(usual - {q.text for q in qs}),
            func.coalesce(ApplicationAnswer.source, "") != answers.OWNER))  # fmt: skip
        if app.status == "READY" and session.scalar(select(ApplicationAnswer.id).where(
                ApplicationAnswer.application_id == app.id, ApplicationAnswer.kind == "written",
                ApplicationAnswer.answer.is_(None)).limit(1)):  # fmt: skip
            _set(session, app, "PREPARING", "system", reason="the form asks more")


def _expire(session: Session, cfg: Config, rep: Report) -> None:
    today = queue.local_day_start(cfg).date()
    for app, opp in session.execute(select(Application, Opportunity).join(
            Opportunity, Opportunity.id == Application.opportunity_id).where(
            Application.status.in_(OPEN))).all():  # fmt: skip
        why = "the posting was closed" if opp.status == "CLOSED" else \
            f"the deadline passed on {opp.deadline}" if opp.deadline and opp.deadline < today \
            else None  # fmt: skip
        if why:
            _set(session, app, "EXPIRED", "system", reason=why)
            rep.expired.append(f"{_name(opp)}: {why}")


def _prepare(cfg: Config, app_id: int, http: httpx.Client | None, st: dict[str, Any],
             rep: Report) -> None:  # fmt: skip
    """Everything before the batches: research, questions, the build of a finished resume."""
    with session_scope(cfg) as s:
        app = s.get(Application, app_id)
        assert app is not None
        opp = s.get(Opportunity, app.opportunity_id)
        assert opp is not None
        if http is not None:
            try:
                _research(s, cfg, opp, http, st)
                note(app, "research", None)
            except Exception as e:
                s.rollback()
                note(app, "research", f"company research failed: {type(e).__name__}")
        if s.scalar(select(ApplicationAnswer.id).where(
                ApplicationAnswer.application_id == app.id).limit(1)) is None:  # fmt: skip
            qs, problem = answers.questions_for(s, app, http)
            try:
                f = answers.facts(cfg, app.variant_id or "", opp.location)
            except (answers.FactsError, answers.variants.VariantError, OSError) as e:
                f, problem = answers.Facts(), f"no facts from your resume: {e}"
            answers.store(s, app, qs, f)
            note(app, "questions", problem)
        note(app, "email", _email(s, cfg, app, opp, st))
        opp_id = opp.id
        item = _item(s, tailor.TASK, "opportunity_id", opp_id)
        built = tailor._last(s, tailor.BUILT, opp_id)
        need_build = item is not None and item.status == "VALID" and (
            built is None or json.loads(built.details_json or "{}")["batch_item"] != item.id)
    if need_build:  # compiles for a while: no session is open
        try:
            b = tailor.build(cfg, opp_id)
            problem = f"tailored copy failed its PDF checks: {b.failures[0]}" if b.failures \
                else None
        except tailor.ERRORS as e:
            problem = f"no tailored copy: {str(e).splitlines()[0]}"
        with session_scope(cfg) as s:
            app = s.get(Application, app_id)
            assert app is not None
            note(app, "resume", problem)


def _export(session: Session, cfg: Config, ids: list[int], rep: Report) -> None:
    """One resume batch and one answers batch for all applications that need them."""
    resumes, texts = [], []
    for app_id in ids:
        app = session.get(Application, app_id)
        assert app is not None
        if app.status != "PREPARING":
            continue
        if _item(session, tailor.TASK, "opportunity_id", app.opportunity_id) is None:
            try:
                resumes.append(tailor.build_input(session, cfg, app.opportunity_id,
                                                  app.variant_id))  # fmt: skip
            except tailor.ERRORS as e:
                note(app, "resume", f"no tailored copy: {str(e).splitlines()[0]}")
        item = _item(session, answers.TASK, "application_id", app.id)
        if item is None or item.status not in ("PENDING", "INVALID"):
            inp = answers.build_input(session, cfg, app)
            asked = {q["id"] for q in json.loads(item.input_json)["questions"]} if item else set()
            if inp is not None and not {q.id for q in inp.questions} <= asked:
                texts.append(inp)
    for task, inputs in ((tailor.TASK, resumes), (answers.TASK, texts)):
        for i in range(0, len(inputs), cfg.batch.size):
            b = claude_batch.export_batch(session, cfg, task, inputs[i : i + cfg.batch.size])
            rep.batches.append(b.id)


def _finish(session: Session, cfg: Config, app_id: int, rep: Report) -> None:
    app = session.get(Application, app_id)
    assert app is not None
    if app.status != "PREPARING":
        return
    opp = session.get(Opportunity, app.opportunity_id)
    assert opp is not None
    waiting = []
    for task, key, value in ((tailor.TASK, "opportunity_id", opp.id),
                             (answers.TASK, "application_id", app.id)):  # fmt: skip
        item = _item(session, task, key, value)
        if item is not None and item.status in ("PENDING", "INVALID"):
            waiting.append(task)
        elif item is not None and item.status == "NEEDS_HUMAN_EDIT":
            note(app, "resume" if task == tailor.TASK else "answers",
                 "no valid tailored copy was written" if task == tailor.TASK else
                 "some answers could not be written; type them yourself")  # fmt: skip
        elif task == tailor.TASK and item is not None and item.status == "VALID" and (
                tailor._last(session, tailor.BUILT, opp.id) is None) and not any(
                n["step"] == "resume" for n in json.loads(app.notes_json)):  # fmt: skip
            waiting.append("resume build")  # imported just now: built by the next pass
    if waiting:
        rep.waiting.update(waiting)
        return
    pdf, _, problems = resume(session, cfg, app)
    if pdf is None:
        note(app, "resume", problems[-1])
        rep.waiting["resume"] += 1
        return
    _set(session, app, "READY", "system")
    rep.ready.append(_name(opp))


# ------------------------------------------------------------------------- owner actions


def _get(session: Session, app_id: int) -> Application:
    app = session.get(Application, app_id)
    if app is None:
        raise ApplyError(f"no application {app_id}")
    return app


def approve(session: Session, cfg: Config, app_id: int, pdf_sha256: str) -> Application:
    """Owner only: approve this exact PDF for this application. Nothing is submitted."""
    app = _get(session, app_id)
    if app.status != "READY":
        raise ApplyError(f"application {app_id} is {app.status}, not READY")
    pdf, kind, problems = resume(session, cfg, app)
    if pdf is None:
        raise ApplyError(problems[-1])
    if sha256_hex(pdf.read_bytes()) != pdf_sha256:
        raise ApplyError("the resume is not the one you reviewed: open it again")
    if kind == "tailored":
        try:
            pdf = tailor.approve(session, cfg, app.opportunity_id, pdf_sha256)
        except tailor.TailorError as e:
            raise ApplyError(str(e)) from None
    app.resume_path, app.resume_sha256 = str(pdf), pdf_sha256
    app.approved_at = utcnow()
    _set(session, app, "APPROVED", "owner", resume=pdf_sha256, kind=kind)
    return app


def approved_resume(app: Application) -> bytes:
    """The approved PDF, if it is still byte for byte the approved one. The bytes that were
    checked are returned, so a file that changes later cannot be the one attached."""
    if app.status != "APPROVED" or not app.resume_path:
        raise ApplyError("approve the application first")
    p = Path(app.resume_path)
    data = p.read_bytes() if p.exists() else b""
    if sha256_hex(data) != app.resume_sha256:
        raise ApplyError("the approved resume changed on disk: approve it again")
    return data


def interview_note(session: Session, app_id: int, text: str) -> Application:
    """What the owner must do before an interview for this job. Empty text removes it. Kept from
    the day they apply; the digest shows it once the application reaches INTERVIEW."""
    app = _get(session, app_id)
    note(app, "interview", text.strip() or None)
    app.updated_at = utcnow()
    return app


def owner_status(session: Session, app_id: int, status: str) -> Application:
    """The owner records what happened, or skips an application."""
    app = _get(session, app_id)
    if status == "APPROVED":
        raise ApplyError("approval needs the resume you reviewed")
    if status == "SUBMITTED" and app.status in OPEN:
        mail.submitted(session, app, utcnow(), actor="owner", reason="recorded by the owner")
        return app
    _set(session, app, status, "owner")
    if status in ("SKIPPED", "WITHDRAWN") and app.outreach_id:
        o = session.get(Outreach, app.outreach_id)
        if o is not None and o.status in ("QUEUED", "AWAITING_AI", "READY", "DRAFTED"):
            queue.cancel(session, o.id, "application skipped")
    if status == "READY":  # un-approve
        app.resume_path = app.resume_sha256 = app.approved_at = None
    return app
