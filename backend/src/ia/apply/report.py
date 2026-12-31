"""The fit report of one job, computed from stored data each time (nothing extra is stored).

How sure each statement is:
  confirmed  a CONFIRMED claim from a project or experience shows it
  partial    only a skills-line claim names it, or only part of it is shown
  missing    the job asks for it and no confirmed claim shows it
  inferred   read by keyword rules, not by the AI reader yet (`requirements_read_by` = rules)
  unknown    the job does not say, so the owner must check. It never counts as eligible.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.ai.schemas import JdExtractOutput
from ia.core.config import Config
from ia.core.models import (
    Claim,
    Company,
    CompanyPage,
    CompanyTarget,
    Contact,
    DiscoveredCompany,
    EligibilityResult,
    JdExtraction,
    MatchAssessment,
    Opportunity,
    Outreach,
    Project,
)
from ia.opportunities import eligibility, scoring, sources
from ia.opportunities.scout import stored_text
from ia.outreach import queue


class Evidence(BaseModel):
    claim_id: str
    text: str
    project: str | None


class Requirement(BaseModel):
    name: str
    preferred: bool
    level: Literal["confirmed", "partial", "missing"]
    evidence: list[Evidence]


class Check(BaseModel):
    rule: str
    reason: str
    quote: str | None


class SourcePage(BaseModel):
    kind: str
    title: str | None
    url: str
    fetched_at: datetime


class Person(BaseModel):
    id: int
    name: str
    role: str | None
    email: str | None
    source: str
    source_url: str | None
    usable: bool


class CompanyBrief(BaseModel):
    description: str | None
    website: str | None
    size: str | None
    technologies: list[str]
    hiring_signals: list[str]
    open_roles: int
    pages: list[SourcePage]
    people: list[Person]
    confidence: str


class FitReport(BaseModel):
    score: float | None
    verdict: str
    eligibility: eligibility.Status | None  # the job page's answer; None = not checked
    requirements_read_by: Literal["ai", "rules", "nobody"]
    requirements: list[Requirement]
    deal_breakers: list[Check]
    unknown: list[Check]
    met: list[Check]
    projects: list[str]
    variant: str | None
    outreach_strategy: str
    posted_on: date | None
    deadline: date | None
    deadline_quote: str | None
    urgency: Literal["expired", "now", "soon", "normal", "unknown"]
    urgency_note: str
    portal: str
    portal_note: str | None
    company: CompanyBrief


def requirements(ex: JdExtractOutput, prof: scoring.Profile,
                 projects: dict[str, str]) -> list[Requirement]:  # fmt: skip
    units, preferred, _ = scoring._jd_units(ex, prof)
    out = []
    for unit, pref in [*((u, False) for u in units), *((p, True) for p in preferred)]:
        options = set(unit) if isinstance(unit, tuple) else {unit}
        hits = [cid for cid, skills in prof.claim_skills.items() if skills & options]
        shown = [cid for cid in hits if prof.claim_project[cid]]
        out.append(Requirement(
            name=scoring._label(unit), preferred=pref,
            level="confirmed" if shown else "partial" if hits else "missing",
            evidence=[Evidence(claim_id=c, text=prof.claim_text[c],
                               project=projects.get(prof.claim_project[c] or ""))
                      for c in (shown or hits)[:3]]))  # fmt: skip
    return out


def urgency(opp: Opportunity, today: date) -> tuple[str, str]:
    if opp.deadline:
        left = (opp.deadline - today).days
        if left < 0:
            return "expired", f"deadline passed on {opp.deadline}"
        note = f"{left} day{'' if left == 1 else 's'} left"
        return ("now" if left <= 3 else "soon" if left <= 10 else "normal"), note
    if opp.posted_on:
        age = (today - opp.posted_on).days
        return "unknown", f"no deadline stated; posted {age} days ago"
    return "unknown", "no deadline or posting date stated"


def company_brief(session: Session, cfg: Config, company_id: str | None,
                  usable: set[int]) -> CompanyBrief:  # fmt: skip
    c = session.get(Company, company_id) if company_id else None
    if c is None:
        return CompanyBrief(description=None, website=None, size=None, technologies=[],
                            hiring_signals=[], open_roles=0, pages=[], people=[],
                            confidence="nothing researched")  # fmt: skip
    meta = session.get(DiscoveredCompany, c.id)
    target = session.get(CompanyTarget, c.id)
    sig: dict[str, Any] = json.loads(target.signals_json or "{}") if target else {}
    pages = session.scalars(select(CompanyPage).where(
        CompanyPage.company_id == c.id, CompanyPage.status == "approved")
        .order_by(CompanyPage.kind, CompanyPage.id)).all()  # fmt: skip
    people = session.scalars(select(Contact).where(
        Contact.company_id == c.id, Contact.status != "blacklisted")
        .order_by(Contact.priority, Contact.id).limit(8)).all()  # fmt: skip
    signals = [f"{k.replace('_', ' ')}: {sig[k]['note']}"
               for k in ("ft_roles_india", "india_presence", "intern_history")
               if sig.get(k, {}).get("note")]  # fmt: skip
    signals += [p["note"] for p in sig.get("_discovery", {}).get("items", []) if p["value"] > 0]
    about = (meta.description or meta.one_liner) if meta else None
    n = len(pages)
    return CompanyBrief(
        description=about, website=(meta.website if meta else None) or c.careers_url,
        size=f"{meta.team_size} people (YC directory)" if meta and meta.team_size else None,
        technologies=sig.get("skill_overlap", {}).get("found", []), hiring_signals=signals,
        open_roles=int(sig.get("_open_relevant_interns", {}).get("value", 0)),
        pages=[SourcePage(kind=p.kind, title=p.title, url=p.url, fetched_at=p.fetched_at)
               for p in pages],
        people=[Person(id=p.id, name=p.name, role=p.role, email=p.email, source=p.source,
                       source_url=p.source_url, usable=p.id in usable) for p in people],
        confidence=f"{n} public page{'' if n == 1 else 's'} read" if n else
        "directory text only" if about else "nothing researched")  # fmt: skip


def strategy(session: Session, opp: Opportunity, usable: list[Contact]) -> str:
    o = session.scalar(select(Outreach).where(
        Outreach.opportunity_id == opp.id, Outreach.status != "CANCELLED")
        .order_by(Outreach.id.desc()).limit(1))  # fmt: skip
    if o is not None:
        c = session.get(Contact, o.contact_id)
        return f"Email to {c.name if c else '?'} is {o.status.lower().replace('_', ' ')}."
    if usable:
        c = usable[0]
        who = f"{c.name}{f' ({c.role})' if c.role else ''}"
        return f"Apply on the portal, and email {who} about this role."
    return "Apply on the portal. No usable public contact was found."


def fit(session: Session, cfg: Config, opp: Opportunity,
        prof: scoring.Profile | None = None) -> FitReport:  # fmt: skip
    from ia.discovery import settings as dsettings
    from ia.discovery.daily import good_contacts

    prof = prof or scoring.load_profile(session, cfg, implied=True)
    names = {p.id: p.name for p in session.scalars(select(Project))}
    row = session.get(JdExtraction, opp.id)
    ex = JdExtractOutput.model_validate_json(row.output_json) if row else None
    el = session.get(EligibilityResult, opp.id)
    ma = session.get(MatchAssessment, opp.id)
    checks: dict[str, list[Check]] = {"INELIGIBLE": [], "UNCERTAIN": [], "ELIGIBLE": []}
    for r in json.loads(el.reasons_json) if el else []:
        checks[r["verdict"]].append(Check(rule=r["rule"], reason=r["reason"], quote=r["quote"]))
    if not stored_text(opp):
        checks["UNCERTAIN"].append(Check(rule="description", quote=None, reason=(
            "the job description could not be read; open the posting")))  # fmt: skip
    if not opp.deadline:
        checks["UNCERTAIN"].append(Check(rule="deadline", reason="no deadline stated", quote=None))
    today = queue.local_day_start(cfg).date()
    level, note = urgency(opp, today)
    usable = good_contacts(session, cfg, opp.company_id, dsettings.load(cfg)) \
        if opp.company_id else []  # fmt: skip
    top = [t["claim_id"] for t in json.loads(ma.top_claims_json)] if ma else []
    ids = [c.project_id for x in top if (c := session.get(Claim, x)) and c.project_id]
    kind = sources.portal_kind(opp.url)
    return FitReport(
        score=ma.score if ma else None, verdict=el.verdict if el else "UNCERTAIN",
        eligibility=eligibility.status(el.verdict, json.loads(el.reasons_json)) if el else None,
        requirements_read_by="nobody" if row is None else "rules" if row.provisional else "ai",
        requirements=requirements(ex, prof, names) if ex else [],
        deal_breakers=checks["INELIGIBLE"], unknown=checks["UNCERTAIN"], met=checks["ELIGIBLE"],
        projects=[names.get(i, i) for i in dict.fromkeys(ids)],
        variant=ma.variant_id if ma else None,
        outreach_strategy=strategy(session, opp, usable), posted_on=opp.posted_on,
        deadline=opp.deadline, deadline_quote=opp.deadline_quote, urgency=level,  # type: ignore[arg-type]
        urgency_note=note, portal=kind, portal_note=sources.MANUAL.get(kind),
        company=company_brief(session, cfg, opp.company_id, {c.id for c in usable}))  # fmt: skip
