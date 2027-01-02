"""Applications (decision 032): the daily digest, each application's fit report, answers and resume,
the owner's approval, and the sources behind the job list.

Approving sends nothing: it records the exact PDF the owner looked at (by its SHA-256). "Open the
form" starts the visible browser of apply/fill.py on this computer; the owner clicks Submit there.
No `from __future__ import annotations`: FastAPI must resolve the local `DB` alias.
"""

import json
from collections.abc import Iterator
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia import runner
from ia.apply import answers, digest, mail, pipeline, report
from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.hashing import sha256_hex
from ia.core.models import (
    Application,
    ApplicationAnswer,
    ApplicationEvent,
    MatchAssessment,
    Opportunity,
    Outreach,
)
from ia.opportunities import sources
from ia.profile import tailor

OwnerStatus = Literal["READY", "PREPARING", "SUBMITTED", "INTERVIEW", "OFFER", "REJECTED",
                      "WITHDRAWN", "SKIPPED"]  # fmt: skip


class ApplicationRow(BaseModel):
    id: int
    opportunity_id: int
    company: str
    title: str
    location: str
    status: str
    score: float | None
    urgency_note: str
    portal: str
    to_answer: int  # questions only the owner can answer
    updated_at: datetime


class NoteOut(BaseModel):
    step: str
    text: str


class AnswerOut(BaseModel):
    id: int
    question: str
    kind: str
    required: bool
    options: list[str]
    answer: str | None
    source: str | None


class ResumeOut(BaseModel):
    kind: Literal["tailored", "fixed"]
    sha256: str | None  # None: no usable PDF
    problems: list[str]
    changes: str | None  # the tailored copy's report


class ApplicationDetail(ApplicationRow):
    portal_url: str | None
    notes: list[NoteOut]
    answers: list[AnswerOut]
    resume: ResumeOut
    email_id: int | None
    email_status: str | None
    events: list[digest.MailLine]
    approved_at: datetime | None
    submitted_at: datetime | None
    interview_at: datetime | None
    fit: report.FitReport


class ApproveIn(BaseModel):
    sha256: str


class ApplicationStatusIn(BaseModel):
    status: OwnerStatus
    interview_at: datetime | None = None


class InterviewNoteIn(BaseModel):
    text: str = Field(max_length=2000)


class AnswerIn(BaseModel):
    answer: str | None


class AssignIn(BaseModel):
    opportunity_id: int


class JobSourceOut(BaseModel):
    company_id: str
    company_name: str
    kind: str
    state: str
    detail: str
    jobs: int
    last_checked: datetime | None
    last_ok: datetime | None
    next_check: datetime | None


class Started(BaseModel):
    pid: int


def make_router(cfg: Config) -> APIRouter:
    router = APIRouter(tags=["applications"])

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

    owner = [Depends(owner_request)]

    def found(s: Session, app_id: int) -> tuple[Application, Opportunity]:
        app = s.get(Application, app_id)
        opp = s.get(Opportunity, app.opportunity_id) if app else None
        if app is None or opp is None:
            raise HTTPException(404, f"no application {app_id}")
        return app, opp

    def row(s: Session, app: Application, opp: Opportunity) -> ApplicationRow:
        m = s.get(MatchAssessment, opp.id)
        today = digest.queue.local_day_start(cfg).date()
        yours = s.scalars(select(ApplicationAnswer.id).where(
            ApplicationAnswer.application_id == app.id, ApplicationAnswer.answer.is_(None),
            ApplicationAnswer.kind.in_(("sensitive", "unknown", "written")))).all()  # fmt: skip
        return ApplicationRow(
            id=app.id, opportunity_id=opp.id, company=opp.company_name, title=opp.title,
            location=opp.location, status=app.status, score=m.score if m else None,
            urgency_note=report.urgency(opp, today)[1], portal=app.portal_kind,
            to_answer=len(yours), updated_at=app.updated_at)  # fmt: skip

    def detail(s: Session, app_id: int) -> ApplicationDetail:
        app, opp = found(s, app_id)
        pdf, kind, problems = pipeline.resume(s, cfg, app)
        changes = tailor.folder(cfg, opp.id) / "report.md"
        email = s.get(Outreach, app.outreach_id) if app.outreach_id else None
        rows = s.scalars(select(ApplicationAnswer).where(
            ApplicationAnswer.application_id == app_id).order_by(ApplicationAnswer.id))
        events = s.scalars(select(ApplicationEvent).where(
            ApplicationEvent.application_id == app_id).order_by(ApplicationEvent.at.desc()))
        return ApplicationDetail(
            **row(s, app, opp).model_dump(), portal_url=app.portal_url,
            notes=[NoteOut.model_validate(n) for n in json.loads(app.notes_json)],
            answers=[AnswerOut(id=a.id, question=a.question, kind=a.kind, required=a.required,
                               options=json.loads(a.options_json), answer=a.answer,
                               source=a.source) for a in rows],
            resume=ResumeOut(
                kind=kind, sha256=sha256_hex(pdf.read_bytes()) if pdf else None,
                problems=problems, changes=changes.read_text(encoding="utf-8")
                if kind == "tailored" and changes.exists() else None),
            email_id=email.id if email else None, email_status=email.status if email else None,
            events=[digest._mail(e) for e in events], approved_at=app.approved_at,
            submitted_at=app.submitted_at, interview_at=app.interview_at,
            fit=report.fit(s, cfg, opp))  # fmt: skip

    @router.get("/digest", response_model=digest.Digest, operation_id="getDigest")
    def get_digest(s: DB) -> digest.Digest:
        """What needs the owner, and what is new since yesterday."""
        return digest.build(s, cfg)

    @router.get("/applications", response_model=list[ApplicationRow],
                operation_id="listApplications")  # fmt: skip
    def list_applications(s: DB) -> list[ApplicationRow]:
        rows = s.execute(select(Application, Opportunity).join(
            Opportunity, Opportunity.id == Application.opportunity_id).order_by(
            Application.updated_at.desc())).all()  # fmt: skip
        return [row(s, a, o) for a, o in rows]

    @router.get("/applications/{app_id}", response_model=ApplicationDetail,
                operation_id="getApplication")  # fmt: skip
    def get_application(app_id: int, s: DB) -> ApplicationDetail:
        return detail(s, app_id)

    @router.get("/applications/{app_id}/resume", operation_id="getApplicationResume",
                response_class=Response)  # fmt: skip
    def get_resume(app_id: int, sha256: str, s: DB) -> Response:
        """The exact PDF with this hash, so what is shown is what gets approved."""
        app, _ = found(s, app_id)
        pdf, _, _ = pipeline.resume(s, cfg, app)
        data = pdf.read_bytes() if pdf else b""
        if sha256_hex(data) != sha256:
            raise HTTPException(409, "the resume changed: reload the page")
        return Response(data, media_type="application/pdf", headers={
            "Content-Disposition": "inline; filename=resume.pdf", "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff"})  # fmt: skip

    @router.get("/opportunities/{opp_id}/fit", response_model=report.FitReport,
                operation_id="getOpportunityFit")  # fmt: skip
    def get_fit(opp_id: int, s: DB) -> report.FitReport:
        opp = s.get(Opportunity, opp_id)
        if opp is None:
            raise HTTPException(404, f"no job {opp_id}")
        return report.fit(s, cfg, opp)

    @router.post("/opportunities/{opp_id}/apply", response_model=ApplicationRow,
                 dependencies=owner, operation_id="startApplication")  # fmt: skip
    def start(opp_id: int, s: DB) -> ApplicationRow:
        """Prepare this job in the next daily run (or `ia apply prepare`), whatever its score."""
        try:
            app = pipeline.start(s, opp_id, actor="owner")
        except pipeline.ApplyError as e:
            raise HTTPException(409, str(e)) from None
        s.flush()
        return row(s, *found(s, app.id))

    @router.post("/applications/{app_id}/approve", response_model=ApplicationDetail,
                 dependencies=owner, operation_id="approveApplication")  # fmt: skip
    def approve(app_id: int, body: ApproveIn, s: DB) -> ApplicationDetail:
        found(s, app_id)
        try:
            pipeline.approve(s, cfg, app_id, body.sha256)
        except pipeline.ApplyError as e:
            raise HTTPException(409, str(e)) from None
        s.flush()
        return detail(s, app_id)

    @router.post("/applications/{app_id}/status", response_model=ApplicationDetail,
                 dependencies=owner, operation_id="setApplicationStatus")  # fmt: skip
    def set_status(app_id: int, body: ApplicationStatusIn, s: DB) -> ApplicationDetail:
        app, _ = found(s, app_id)
        try:
            if app.status != body.status:
                pipeline.owner_status(s, app_id, body.status)
        except pipeline.ApplyError as e:
            raise HTTPException(409, str(e)) from None
        if body.interview_at is not None:
            if body.status != "INTERVIEW":
                raise HTTPException(422, "an interview time needs the status INTERVIEW")
            app.interview_at = body.interview_at
        s.flush()
        return detail(s, app_id)

    @router.post("/applications/{app_id}/interview-note", response_model=ApplicationDetail,
                 dependencies=owner, operation_id="setInterviewNote")  # fmt: skip
    def set_interview_note(app_id: int, body: InterviewNoteIn, s: DB) -> ApplicationDetail:
        found(s, app_id)
        pipeline.interview_note(s, app_id, body.text)
        s.flush()
        return detail(s, app_id)

    @router.patch("/applications/answers/{answer_id}", response_model=AnswerOut,
                  dependencies=owner, operation_id="setApplicationAnswer")  # fmt: skip
    def set_answer(answer_id: int, body: AnswerIn, s: DB) -> AnswerOut:
        if s.get(ApplicationAnswer, answer_id) is None:
            raise HTTPException(404, f"no answer {answer_id}")
        try:
            a = answers.set_answer(s, answer_id, body.answer)
        except ValueError as e:
            raise HTTPException(409, str(e)) from None
        return AnswerOut(id=a.id, question=a.question, kind=a.kind, required=a.required,
                         options=json.loads(a.options_json), answer=a.answer,
                         source=a.source)  # fmt: skip

    @router.post("/applications/{app_id}/fill", response_model=Started, dependencies=owner,
                 operation_id="fillApplication")  # fmt: skip
    def fill(app_id: int, s: DB) -> Started:
        """Open the form in a visible browser and fill it. Never submits."""
        app, _ = found(s, app_id)
        try:
            pipeline.approved_resume(app)
        except pipeline.ApplyError as e:
            raise HTTPException(409, str(e)) from None
        if not app.portal_url:
            raise HTTPException(409, "this job has no application link")
        return Started(pid=runner.open_form(cfg, app_id))

    @router.post("/application-emails/{event_id}/assign", response_model=ApplicationRow,
                 dependencies=owner, operation_id="assignApplicationEmail")  # fmt: skip
    def assign(event_id: int, body: AssignIn, s: DB) -> ApplicationRow:
        if s.get(ApplicationEvent, event_id) is None or s.get(
                Opportunity, body.opportunity_id) is None:  # fmt: skip
            raise HTTPException(404, "no such email or job")
        try:
            app = mail.assign(s, event_id, body.opportunity_id)
        except ValueError as e:
            raise HTTPException(409, str(e)) from None
        s.flush()
        return row(s, *found(s, app.id))

    @router.get("/sources", response_model=list[JobSourceOut], operation_id="listSources")
    def list_sources(s: DB) -> list[JobSourceOut]:
        """Every place jobs come from, and whether it is being read."""
        return [JobSourceOut.model_validate(p, from_attributes=True) for p in sources.overview(s)]

    return router
