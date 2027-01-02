"""What needs the owner now, and what changed: one summary for the dashboard and the daily email."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ia.apply.pipeline import OPEN, next_up
from ia.apply.report import urgency
from ia.core.config import Config
from ia.core.models import (
    Application,
    ApplicationEvent,
    Batch,
    EligibilityResult,
    EmailEvent,
    MatchAssessment,
    Opportunity,
    Outreach,
    utcnow,
)
from ia.opportunities import alerts, roles, sources
from ia.outreach import gmail, queue

SOON_DAYS = 10
NEW_JOBS = 8
NEXT_UP = 5


class JobLine(BaseModel):
    opportunity_id: int
    application_id: int | None
    company: str
    title: str
    location: str
    score: float | None
    note: str
    url: str = ""


class MailLine(BaseModel):
    event_id: int
    application_id: int | None
    kind: str
    sender: str
    subject: str
    reason: str
    at: datetime


class Digest(BaseModel):
    preparing: list[JobLine]
    ready: list[JobLine]
    to_submit: list[JobLine]
    interviews: list[JobLine]
    new_jobs: list[JobLine]
    next_up: list[JobLine]  # what to apply to now, best first
    applied_today: int
    daily_target: int
    deadlines: list[JobLine]
    mail: list[MailLine]  # recent emails about applications
    unlinked: list[MailLine]  # emails that need the owner to say which job they are about
    replies: list[str]
    drafts_waiting: int  # outreach emails waiting for approval
    drafts: list[str]  # who they are to
    followups_open: int
    batches: list[str]  # Claude Code batches nobody has processed yet
    sources: dict[str, int]  # state -> number of places
    failing: list[str]
    warnings: list[str]


def _line(o: Opportunity, app: Application | None, score: float | None, note: str) -> JobLine:
    return JobLine(opportunity_id=o.id, application_id=app.id if app else None,
                   company=o.company_name, title=o.title, location=o.location, score=score,
                   note=note, url=o.url or "")  # fmt: skip


def _interview(app: Application, cfg: Config) -> str:
    """When it is and what the owner wanted to do before it."""
    if app.interview_at is None:
        when = "no time recorded"
    else:
        at = queue.as_utc(app.interview_at)
        when = f"{at.astimezone(ZoneInfo(cfg.outreach.timezone)):%a %d %b, %H:%M}"
        if at < utcnow():
            return f"was on {when}. Record how it went, or the time of the next round"
    notes = [n["text"] for n in json.loads(app.notes_json) if n["step"] == "interview"]
    return ". ".join([when, *notes])


def _mail(e: ApplicationEvent) -> MailLine:
    return MailLine(event_id=e.id, application_id=e.application_id, kind=e.kind,
                    sender=e.sender or "", subject=e.subject or "", reason=e.reason or "",
                    at=e.at)  # fmt: skip


def build(session: Session, cfg: Config, since: datetime | None = None) -> Digest:
    today: date = queue.local_day_start(cfg).date()
    since = since or utcnow() - timedelta(days=1)
    rows = session.execute(
        select(Opportunity, Application, MatchAssessment.score, EligibilityResult.verdict)
        .join(Application, Application.opportunity_id == Opportunity.id, isouter=True)
        .join(MatchAssessment, MatchAssessment.opportunity_id == Opportunity.id, isouter=True)
        .join(EligibilityResult, EligibilityResult.opportunity_id == Opportunity.id, isouter=True)
    ).all()
    by: dict[str, list[JobLine]] = {"PREPARING": [], "READY": [], "APPROVED": [], "INTERVIEW": []}
    new, due = [], []
    for o, app, score, verdict in rows:
        if app is not None and app.status in by:
            by[app.status].append(_line(o, app, score, _interview(app, cfg)
                                        if app.status == "INTERVIEW" else urgency(o, today)[1]))
        live = o.status in ("NEW", "SHORTLISTED") and verdict != "INELIGIBLE"
        good = (score or 0) >= cfg.apply.min_score or o.status == "SHORTLISTED" or app is not None
        if live and good and roles.is_target(o.role_family):
            if app is None and queue.as_utc(o.first_seen_at) >= since:
                new.append(_line(o, app, score, urgency(o, today)[1]))
            if o.deadline and 0 <= (o.deadline - today).days <= SOON_DAYS and (
                    app is None or app.status in OPEN):  # fmt: skip
                due.append((o.deadline, _line(o, app, score, urgency(o, today)[1])))
    events = session.scalars(select(ApplicationEvent).order_by(ApplicationEvent.at.desc())).all()
    replies = []
    for e, o in session.execute(select(EmailEvent, Outreach).join(
            Outreach, Outreach.id == EmailEvent.outreach_id).where(
            EmailEvent.kind == "reply", EmailEvent.at >= since)).all():  # fmt: skip
        kind = json.loads(e.details_json or "{}").get("class", "not read yet")
        replies.append(f"{o.company_name}: {kind.replace('_', ' ')}")
    places = sources.overview(session)
    states: dict[str, int] = {}
    for p in places:
        states[p.state] = states.get(p.state, 0) + 1

    def count(*where: Any) -> int:
        return session.scalar(select(func.count(Outreach.id)).where(*where)) or 0

    warning = gmail.token_warning(cfg)
    applied = session.scalar(select(func.count(Application.id)).where(
        Application.submitted_at >= queue.local_day_start(cfg).astimezone(UTC))) or 0  # fmt: skip
    return Digest(
        preparing=by["PREPARING"], ready=by["READY"], to_submit=by["APPROVED"],
        interviews=by["INTERVIEW"],
        new_jobs=sorted(new, key=lambda x: (not roles.is_india(x.location),
                                            -(x.score or 0)))[:NEW_JOBS],
        next_up=[_line(o, None, score, "; ".join(filter(None, (known, urgency(o, today)[1]))))
                 for o, score, known in next_up(session, cfg)[:NEXT_UP]],
        applied_today=applied, daily_target=cfg.apply.daily_target,
        deadlines=[x for _, x in sorted(due, key=lambda d: d[0])],
        mail=[_mail(e) for e in events if e.application_id and queue.as_utc(e.at) >= since],
        # A job alert that names a known company is not about an application.
        unlinked=[_mail(e) for e in events if e.application_id is None
                  and not (e.kind == "ambiguous" and alerts.site_of(e.sender or ""))
                  and queue.as_utc(e.at) >= utcnow() - timedelta(days=30)],
        replies=replies, drafts_waiting=count(Outreach.status == "DRAFTED"),
        drafts=list(session.scalars(select(Outreach.company_name).where(
            Outreach.status == "DRAFTED").order_by(Outreach.id))),
        followups_open=count(Outreach.kind == "followup", Outreach.status.in_(queue.LIVE)),
        batches=list(session.scalars(select(Batch.id).where(
            Batch.status.in_(("EXPORTED", "PARTIAL"))).order_by(Batch.created_at))),
        sources=states, failing=[p.company_name for p in places if p.state == "unavailable"],
        warnings=[warning] if warning else [])  # fmt: skip


def text(d: Digest, cfg: Config) -> tuple[str, str] | None:
    """(subject, body) of the daily email, or None when nothing needs the owner."""
    parts: list[str] = []

    def section(title: str, lines: list[str]) -> None:
        if lines:
            parts.append("\n".join([title, *[f"- {x}" for x in lines], ""]))

    def job(x: JobLine) -> str:
        score = f"fit {x.score:g}, " if x.score is not None else ""
        return f"{x.company}, {x.title} ({x.location[:60]}): {score}{x.note}"

    section("Emails ready for your approval (http://localhost:3000/pipeline)",
            [", ".join(d.drafts)] if d.drafts else [])  # fmt: skip
    section("Applications ready for your approval", [job(x) for x in d.ready])
    section("Approved, waiting for you to submit", [job(x) for x in d.to_submit])
    section("Interviews: before you go in",
            [f"{x.company}, {x.title}: {x.note}\n  Reread your answers: "
             f"http://localhost:3000/applications/{x.application_id}"
             for x in d.interviews])  # fmt: skip
    section("Emails about your applications",
            [f"{m.kind.replace('_', ' ')}: {m.subject}" for m in d.mail])  # fmt: skip
    section("Replies to your emails", d.replies)
    section("Emails I could not match to a job", [m.subject for m in d.unlinked])
    section("Deadlines in the next 10 days", [job(x) for x in d.deadlines])
    section("Being prepared", [job(x) for x in d.preparing])
    section("New jobs that fit", [job(x) for x in d.new_jobs])
    if not parts:
        return None
    if d.next_up and d.applied_today < d.daily_target:
        rest = parts[:]
        parts.clear()
        section(f"Apply to these next ({d.applied_today} of {d.daily_target} today)",
                [f"{job(x)}\n  {x.url}" for x in d.next_up])  # fmt: skip
        parts += rest
    if d.batches and not cfg.apply.run_claude:
        section("Waiting for Claude Code. Type in the Internship_Agent folder",
                [f"process batch {b}" for b in d.batches])  # fmt: skip
    section("Warnings", d.warnings)
    parts.append("Open http://localhost:3000/applications/queue\n"
                 "Nothing is submitted or sent until you approve it.")  # fmt: skip
    bits = [f"{n} {what}" for n, what in ((len(d.drafts), "emails to approve"),
                                          (len(d.ready), "ready to approve"),
                                          (len(d.interviews), "in interviews"),
                                          (len(d.new_jobs), "new jobs"),
                                          (len(d.deadlines), "deadlines")) if n]  # fmt: skip
    return f"[Internships] {', '.join(bits) or 'news about your applications'}", "\n".join(parts)
