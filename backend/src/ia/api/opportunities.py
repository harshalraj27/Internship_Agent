"""/opportunities and /companies endpoints (Phase 2): open roles, job detail, manual add,
shortlist/skip, company targets (flag + signals), company pages and size/stage (auto-accepted,
owner hides or edits: decision 014), boards.

Owner actions use the same guard as /profile (JSON content type + allowed origin).
No `from __future__ import annotations` here: FastAPI must resolve the local `DB` alias.
"""

import json
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.apply import explain
from ia.core import states
from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.models import (
    BoardFetch,
    Company,
    CompanyPage,
    CompanyProfile,
    CompanyTarget,
    EligibilityResult,
    JdExtraction,
    JdLabel,
    MatchAssessment,
    Opportunity,
    OpportunitySource,
)
from ia.opportunities import eligibility, roles
from ia.opportunities import labels as labels_mod
from ia.opportunities import pages as pages_mod
from ia.opportunities import profiles as profiles_mod
from ia.opportunities import scout as scout_mod
from ia.opportunities import targets as targets_mod

Verdict = Literal["ELIGIBLE", "INELIGIBLE", "UNCERTAIN"]


class SourceOut(BaseModel):
    source: str
    external_id: str
    url: str | None
    fetched_at: datetime


class OpportunityRow(BaseModel):
    id: int
    title: str
    company_id: str | None
    company_name: str
    location: str
    url: str | None
    status: str
    role_family: str
    verdict: Verdict | None
    eligibility: eligibility.Status | None  # the job page's answer; None = not checked
    is_research: bool
    place: Literal["near", "visa_offered", "abroad"]  # near = in India, or remote with no country
    score: float | None
    variant_id: str | None
    sources: list[str]
    first_seen_at: datetime
    last_seen_at: datetime


class Reason(BaseModel):
    rule: str
    verdict: Verdict
    reason: str
    quote: str | None


class Dimension(BaseModel):
    score: float
    weight: float
    note: str


class TopClaim(BaseModel):
    claim_id: str
    project: str | None
    skills: list[str]


class ExtractionOut(BaseModel):
    backend: str
    provisional: bool
    prompt_version: str
    output: dict[str, Any]


class LabelOut(BaseModel):
    relevance: Literal["relevant", "maybe", "no"] | None
    eligibility_correct: bool | None
    verdict_at_label: str | None
    updated_at: datetime


class LabelIn(BaseModel):
    """Send only the part being set; an explicit null clears that part."""

    relevance: Literal["relevant", "maybe", "no"] | None = None
    eligibility_correct: bool | None = None


class OpportunityDetail(OpportunityRow):
    label: LabelOut | None
    jd_text: str
    source_rows: list[SourceOut]
    extraction: ExtractionOut | None
    reasons: list[Reason]
    rules_version: str | None
    dims: dict[str, Dimension]
    matched: list[str]
    missing: list[str]
    top_claims: list[TopClaim]
    explanation: str | None
    weights_version: str | None
    decision: explain.Decision  # why it was rejected, held back, not prepared or scored lower


class Signal(BaseModel):
    value: float
    note: str = ""
    weight: float | None = None
    share: float | None = None
    found: list[str] | None = None
    matched: list[str] | None = None


class CompanyRow(BaseModel):
    id: str
    name: str
    ats: str | None
    mode: str
    careers_url: str | None
    removed: bool
    flag: Literal["posting_open", "speculative", "ignored"] | None
    eligibility: str | None
    score: float | None
    open_relevant_interns: int
    signals: dict[str, Signal]
    size_stage: Signal | None  # additive points (startup bonus / large penalty), not a signal
    computed_at: datetime | None


class PageOut(BaseModel):
    id: int
    url: str
    kind: str
    status: Literal["proposed", "approved", "generic", "rejected"]
    http_status: int | None
    title: str | None
    text: str
    content_hash: str
    fetched_at: datetime


class BoardFetchOut(BaseModel):
    fetched_at: datetime
    ats_kind: str
    status: str
    http_status: int | None
    job_count: int
    india: int | None
    relevant_ft_india: int | None
    interns: list[dict[str, str]]
    error: str | None


class ProfileOut(BaseModel):
    employees: int | None
    employees_url: str | None
    employees_quote: str | None
    stage: str | None
    stage_url: str | None
    stage_quote: str | None
    status: Literal["proposed", "approved", "rejected", "owner_edit"]
    proposed_at: datetime
    decided_at: datetime | None


class ProfileDecisionIn(BaseModel):
    status: Literal["approved", "rejected"]


class ProfileEditIn(BaseModel):
    employees: int | None = None
    stage: str | None = None


class CompanyDetail(CompanyRow):
    notes: str | None
    size: str | None
    stage: str | None
    profile: ProfileOut | None  # size/stage with quoted sources (auto-accepted; owner edits)
    pages: list[PageOut]
    board_fetches: list[BoardFetchOut]
    opportunities: list[OpportunityRow]


class StatusIn(BaseModel):
    status: Literal["SHORTLISTED", "SKIPPED", "NEW"]


class AddIn(BaseModel):
    company: str
    title: str
    location: str
    url: str | None = None
    text: str | None = None


class PageDecisionIn(BaseModel):
    url: str | None = None  # None = every proposed page
    status: Literal["approved", "rejected"]


def make_router(cfg: Config) -> APIRouter:
    router = APIRouter(tags=["opportunities"])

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

    def _row(s: Session, o: Opportunity) -> OpportunityRow:
        e = s.get(EligibilityResult, o.id)
        m = s.get(MatchAssessment, o.id)
        reasons = json.loads(e.reasons_json) if e else []
        near = roles.is_india(o.location) or roles.is_remote_unspecified(o.location)
        visa = any(r["rule"] == "visa_offered" for r in reasons)
        srcs = s.scalars(
            select(OpportunitySource.source).where(OpportunitySource.opportunity_id == o.id)
        )
        return OpportunityRow(
            id=o.id, title=o.title, company_id=o.company_id, company_name=o.company_name,
            location=o.location, url=o.url, status=o.status, role_family=o.role_family,
            verdict=e.verdict if e else None,
            eligibility=eligibility.status(e.verdict, reasons) if e else None,
            is_research=bool(e and e.is_research),
            place="near" if near else "visa_offered" if visa else "abroad",
            score=m.score if m else None, variant_id=m.variant_id if m else None,
            sources=sorted(set(srcs)), first_seen_at=o.first_seen_at, last_seen_at=o.last_seen_at,
        )  # fmt: skip

    def _detail(s: Session, o: Opportunity) -> OpportunityDetail:
        base = _row(s, o).model_dump()
        e = s.get(EligibilityResult, o.id)
        m = s.get(MatchAssessment, o.id)
        x = s.get(JdExtraction, o.id)
        lab = s.get(JdLabel, o.id)
        jd = Path(o.jd_path)
        return OpportunityDetail(
            **base,
            label=LabelOut(
                relevance=lab.relevance,
                eligibility_correct=lab.eligibility_correct,
                verdict_at_label=lab.verdict_at_label,
                updated_at=lab.updated_at,
            )
            if lab
            else None,  # fmt: skip
            jd_text=jd.read_text(encoding="utf-8") if jd.exists() else "",
            source_rows=[
                SourceOut(
                    source=r.source, external_id=r.external_id, url=r.url, fetched_at=r.fetched_at
                )  # fmt: skip
                for r in s.scalars(
                    select(OpportunitySource).where(OpportunitySource.opportunity_id == o.id)
                )
            ],
            extraction=ExtractionOut(
                backend=x.backend,
                provisional=x.provisional,
                prompt_version=x.prompt_version,
                output=json.loads(x.output_json),
            )
            if x
            else None,  # fmt: skip
            reasons=[Reason(**r) for r in json.loads(e.reasons_json)] if e else [],
            rules_version=e.rules_version if e else None,
            dims={k: Dimension(**v) for k, v in json.loads(m.dims_json).items()} if m else {},
            matched=json.loads(m.matched_json) if m else [],
            missing=json.loads(m.missing_json) if m else [],
            top_claims=[TopClaim(**t) for t in json.loads(m.top_claims_json)] if m else [],
            explanation=m.explanation if m else None,
            weights_version=m.weights_version if m else None,
            decision=explain.decision(s, cfg, o),
        )

    def _company_row(s: Session, c: Company) -> CompanyRow:
        t = s.get(CompanyTarget, c.id)
        sig = json.loads(t.signals_json) if t else {}
        n = int(sig.pop("_open_relevant_interns", {}).get("value", 0))
        adj = sig.pop("_size_stage", None)
        return CompanyRow(
            id=c.id, name=c.name, ats=f"{c.ats_kind}:{c.ats_token}" if c.ats_kind else None,
            mode=c.mode, careers_url=c.careers_url, removed=c.removed_at is not None,
            flag=t.flag if t else None, eligibility=t.eligibility if t else None,
            score=t.score if t else None, open_relevant_interns=n,
            signals={k: Signal(**v) for k, v in sig.items() if not k.startswith("_")},
            size_stage=Signal(**adj) if adj else None,
            computed_at=t.computed_at if t else None,
        )  # fmt: skip

    @router.get("/opportunities", response_model=list[OpportunityRow],
                operation_id="listOpportunities")  # fmt: skip
    def list_opportunities(s: DB) -> list[OpportunityRow]:
        rows = [_row(s, o) for o in s.scalars(select(Opportunity))]
        return sorted(rows, key=lambda r: (r.score is None, -(r.score or 0), r.id))

    @router.get("/opportunities/{opp_id}", response_model=OpportunityDetail,
                operation_id="getOpportunity")  # fmt: skip
    def get_opportunity(opp_id: int, s: DB) -> OpportunityDetail:
        o = s.get(Opportunity, opp_id)
        if o is None:
            raise HTTPException(404, f"no opportunity {opp_id}")
        return _detail(s, o)

    @router.post("/opportunities/{opp_id}/status", response_model=OpportunityRow,
                 operation_id="setOpportunityStatus", dependencies=[Owner])  # fmt: skip
    def set_status(opp_id: int, body: StatusIn, s: DB) -> OpportunityRow:
        o = s.get(Opportunity, opp_id)
        if o is None:
            raise HTTPException(404, f"no opportunity {opp_id}")
        try:
            states.transition(s, "opportunity", o, str(o.id), body.status, actor="owner")
        except states.InvalidTransition as e:
            raise HTTPException(409, str(e)) from None
        s.flush()
        return _row(s, o)

    @router.post("/opportunities/{opp_id}/label", response_model=OpportunityDetail,
                 operation_id="labelOpportunity", dependencies=[Owner])  # fmt: skip
    def label_opportunity(opp_id: int, body: LabelIn, s: DB) -> OpportunityDetail:
        parts = {k: getattr(body, k) for k in body.model_fields_set}
        if not parts:
            raise HTTPException(422, "send relevance and/or eligibility_correct")
        try:
            labels_mod.set_label(s, opp_id, **parts)
        except labels_mod.LabelError as e:
            raise HTTPException(404, str(e)) from None
        s.flush()
        return _detail(s, s.get(Opportunity, opp_id))

    @router.post("/opportunities", response_model=OpportunityDetail,
                 operation_id="addOpportunity", dependencies=[Owner])  # fmt: skip
    def add_opportunity(body: AddIn, s: DB) -> OpportunityDetail:
        try:
            u, _ = scout_mod.add_manual(s, cfg, company=body.company, title=body.title,
                                        location=body.location, url=body.url,
                                        text=body.text)  # fmt: skip
        except scout_mod.AddError as e:
            raise HTTPException(422, str(e)) from None
        s.flush()
        return _detail(s, u.opp)

    @router.get("/companies", response_model=list[CompanyRow], operation_id="listCompanies")
    def list_companies(s: DB) -> list[CompanyRow]:
        return [_company_row(s, c) for c in s.scalars(select(Company).order_by(Company.id))]

    @router.get("/companies/{company_id}", response_model=CompanyDetail,
                operation_id="getCompany")  # fmt: skip
    def get_company(company_id: str, s: DB) -> CompanyDetail:
        c = s.get(Company, company_id)
        if c is None:
            raise HTTPException(404, f"no company {company_id}")
        entry = json.loads(c.entry_json)
        fetches = s.scalars(
            select(BoardFetch).where(BoardFetch.company_id == c.id)
            .order_by(BoardFetch.fetched_at.desc()).limit(20)
        ).all()  # fmt: skip
        bf = []
        for f in fetches:
            sm = json.loads(f.summary_json) if f.summary_json else {}
            bf.append(BoardFetchOut(
                fetched_at=f.fetched_at, ats_kind=f.ats_kind, status=f.status,
                http_status=f.http_status, job_count=f.job_count, india=sm.get("india"),
                relevant_ft_india=sm.get("relevant_ft_india"),
                interns=[{k: str(v) for k, v in i.items()} for i in sm.get("interns", [])],
                error=f.error,
            ))  # fmt: skip
        pages = s.scalars(select(CompanyPage).where(CompanyPage.company_id == c.id)).all()
        opps = s.scalars(select(Opportunity).where(Opportunity.company_id == c.id)).all()
        prof = s.get(CompanyProfile, c.id)
        return CompanyDetail(
            **_company_row(s, c).model_dump(),
            notes=entry.get("notes"), size=entry.get("size"), stage=entry.get("stage"),
            profile=ProfileOut.model_validate(prof, from_attributes=True) if prof else None,
            pages=[PageOut(id=p.id, url=p.url, kind=p.kind, status=p.status,
                           http_status=p.http_status, title=p.title, text=p.text,
                           content_hash=p.content_hash, fetched_at=p.fetched_at)
                   for p in pages],
            board_fetches=bf,
            opportunities=[_row(s, o) for o in opps],
        )  # fmt: skip

    @router.post("/companies/{company_id}/pages/decide", response_model=list[str],
                 operation_id="decideCompanyPages", dependencies=[Owner])  # fmt: skip
    def decide_pages(company_id: str, body: PageDecisionIn, s: DB) -> list[str]:
        try:
            return pages_mod.decide(s, company_id, body.url, body.status)
        except pages_mod.PageError as e:
            raise HTTPException(404, str(e)) from None

    @router.post("/companies/{company_id}/profile/decide", response_model=list[str],
                 operation_id="decideCompanyProfile", dependencies=[Owner])  # fmt: skip
    def decide_profile(company_id: str, body: ProfileDecisionIn, s: DB) -> list[str]:
        """Approve/reject the proposed size/stage. Takes effect on the next scout (or
        `ia targets --recompute`)."""
        try:
            done = profiles_mod.decide(s, company_id, body.status)
        except profiles_mod.ProfileError as e:
            raise HTTPException(404, str(e)) from None
        targets_mod.compute(s, cfg)  # the score shown should reflect the decision now
        return done

    @router.post("/companies/{company_id}/profile", response_model=ProfileOut,
                 operation_id="editCompanyProfile", dependencies=[Owner])  # fmt: skip
    def edit_profile(company_id: str, body: ProfileEditIn, s: DB) -> ProfileOut:
        """Owner sets size/stage directly; replaces the quoted values."""
        try:
            row = profiles_mod.owner_edit(s, company_id, employees=body.employees,
                                          stage=body.stage)  # fmt: skip
        except profiles_mod.ProfileError as e:
            raise HTTPException(422, str(e)) from None
        s.flush()
        targets_mod.compute(s, cfg)
        return ProfileOut.model_validate(row, from_attributes=True)

    return router
