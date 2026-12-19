"""Phase 4 API: Discover page, owner hide, Proposed (auto) contacts with evidence, Add from X,
X DM owner actions, and the Today extras (last daily run, Gmail token days, DMs to send).
Owner actions need Content-Type: application/json and an allowed Origin, like the rest."""

import json
from collections.abc import Iterator
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.models import (
    Company,
    CompanyTarget,
    Contact,
    ContactEvidence,
    DailyRun,
    DiscoveredCompany,
    Outreach,
)

Bucket = Literal["INDIA", "REMOTE_FRIENDLY", "ABROAD_ONSITE"]


class DiscoverRow(BaseModel):
    id: str
    name: str
    source: str
    bucket: str
    yc_batch: str | None
    team_size: int | None
    one_liner: str | None
    website: str | None
    yc_page: str | None
    skill_overlap: float | None  # share of skills found that have CONFIRMED claims; None = no data
    skills_matched: list[str]
    skills_found: int
    score: float | None
    raw_score: float | None  # unclamped total (the shown score is clamped to 0..100)
    eligibility: str | None
    eligibility_reason: str | None
    board: str | None
    contacts: int  # sendable (active, with an address)
    hidden: bool
    contacted: bool


class HideIn(BaseModel):
    hidden: bool
    reason: str


class ContactEvidenceOut(BaseModel):
    source_kind: str
    url: str
    quote: str
    fetched_at: datetime


class ProposedContact(BaseModel):
    id: int
    name: str
    email: str | None
    role: str | None
    company_id: str | None
    company_name: str
    greet_as: str
    status: str
    priority: int
    sendable: bool
    relevance_note: str | None
    evidence: list[ContactEvidenceOut]


class XIn(BaseModel):
    url: str
    text: str
    as_: Literal["opportunity", "company"]
    company: str
    name: str | None = None
    website: str | None = None
    title: str | None = None
    location: str | None = None


class XOut(BaseModel):
    id: int
    url: str
    company_id: str | None
    contact_id: int | None
    opportunity_id: int | None


class DmIn(BaseModel):
    note: str | None = None


class DmOut(BaseModel):
    id: int
    status: str
    text: str | None = None
    warnings: list[str] = []  # style only; never blocks


class DailyOut(BaseModel):
    run_date: str
    status: str
    finished_at: datetime | None
    batch_id: str | None
    summary: dict


class LinkOut(BaseModel):
    label: str
    url: str


class FounderOut(BaseModel):
    name: str
    title: str
    links: list[LinkOut]


class ElsewhereOut(BaseModel):
    email: str
    url: str


class NeedsContact(BaseModel):
    """A best-fit company with no sendable address. Links are for the owner; never fetched."""

    company: str
    name: str
    one_liner: str
    domain: str | None
    location: str | None
    skills: list[str]
    links: list[LinkOut]
    founders: list[FounderOut]
    elsewhere: list[ElsewhereOut]  # addresses seen on another domain, not used
    command: str


class XFounder(BaseModel):
    name: str
    role: str
    x: str | None  # https://x.com/<handle>; a link for the owner, never fetched
    company_account: bool  # the link is the company's account, not the person's


class XFounderCompany(BaseModel):
    company: str
    name: str
    one_liner: str
    domain: str
    location: str | None
    skills: list[str]
    lead_project: str | None
    founders: list[XFounder]


class XFounders(BaseModel):
    items: list[XFounderCompany]
    available: int
    no_x_link: int  # uncontacted target companies with no founder X link stored


class XFounderSentIn(BaseModel):
    founder: str


class PollerOut(BaseModel):
    """The approvals poller's last finished cycle (heartbeat file), for the sidebar dot."""

    enabled: bool
    every_s: int
    at: datetime | None
    ok: bool | None
    error: str | None  # exception type name only


class TodayExtra(BaseModel):
    daily: DailyOut | None
    poller: PollerOut
    gmail_days_left: int | None  # Testing mode only
    gmail_warning: str | None
    dms_to_send: list[DmOut]
    discovered: dict[str, int]
    proposed_names: int  # founder names without an address (not sendable)
    needs_contact: list[NeedsContact]


def make_router(cfg: Config) -> APIRouter:
    router = APIRouter(tags=["discovery"])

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

    @router.get("/discover", response_model=list[DiscoverRow], operation_id="listDiscover")
    def list_discover(s: DB, bucket: Bucket | None = None, hidden: bool = False,
                      limit: int = 200) -> list[DiscoverRow]:  # fmt: skip
        from ia.discovery.daily import contacted_companies

        q = select(DiscoveredCompany, Company, CompanyTarget).join(
            Company, Company.id == DiscoveredCompany.company_id).outerjoin(
            CompanyTarget, CompanyTarget.company_id == Company.id).where(
            Company.removed_at.is_(None), DiscoveredCompany.hidden.is_(hidden))  # fmt: skip
        if bucket:
            q = q.where(DiscoveredCompany.location_bucket == bucket)
        done = contacted_companies(s)
        sendable: dict[str, int] = {}
        for cid in s.scalars(select(Contact.company_id).where(
                Contact.status == "active", Contact.email.is_not(None))):  # fmt: skip
            if cid:
                sendable[cid] = sendable.get(cid, 0) + 1
        rows = []
        for m, c, t in s.execute(q):
            sig = json.loads(t.signals_json or "{}") if t else {}
            raw = sig.get("_raw_score", {}).get("value")
            so = sig.get("skill_overlap")
            ats = json.loads(c.entry_json).get("ats") or {}
            rows.append(DiscoverRow(
                id=c.id, name=c.name, source=m.source, bucket=m.location_bucket,
                yc_batch=m.yc_batch, team_size=m.team_size, one_liner=m.one_liner,
                website=m.website, yc_page=m.yc_page,
                skill_overlap=so["value"] if so else None,
                skills_matched=so.get("matched", []) if so else [],
                skills_found=len(so.get("found", [])) if so else 0,
                score=t.score if t else None,
                raw_score=raw, eligibility=t.eligibility if t else None,
                eligibility_reason=t.eligibility_reason if t else None,
                board=f"{ats['kind']}:{ats['token']}" if ats else None,
                contacts=sendable.get(c.id, 0), hidden=m.hidden,
                contacted=c.id.lower() in done and not m.hidden))  # fmt: skip
        # Skill overlap first (no matched skill = `ia daily` never queues it), then raw score.
        rows.sort(key=lambda r: (not r.skills_matched,
                                 -(r.raw_score if r.raw_score is not None else -1)))  # fmt: skip
        return rows[:limit]

    @router.post("/companies/{company_id}/hide", response_model=DiscoverRow | None,
                 operation_id="hideCompany", dependencies=[Owner])  # fmt: skip
    def hide(company_id: str, body: HideIn, s: DB) -> None:
        from ia.discovery import registry

        c = s.get(Company, company_id)
        if c is None:
            raise HTTPException(404, f"no company {company_id}")
        if not body.reason.strip():
            raise HTTPException(422, "give a reason (kept in the audit log)")
        m = s.get(DiscoveredCompany, company_id) or registry.upsert_meta(
            s, company_id, registry.Found(name=c.name, source="owner"))
        m.hidden = body.hidden
        audit.record(s, actor="owner", action="company_hide" if body.hidden else "company_unhide",
                     entity_type="company", entity_id=company_id,
                     details={"reason": body.reason.strip()})  # fmt: skip
        return None

    @router.get("/contacts/proposed", response_model=list[ProposedContact],
                operation_id="listProposedContacts")  # fmt: skip
    def proposed(s: DB) -> list[ProposedContact]:
        out = []
        q = select(Contact).where(Contact.origin == "auto").order_by(
            Contact.company_name, Contact.priority, Contact.id)
        for c in s.scalars(q):
            ev = s.scalars(select(ContactEvidence).where(ContactEvidence.contact_id == c.id))
            out.append(ProposedContact(
                id=c.id, name=c.name, email=c.email, role=c.role, company_id=c.company_id,
                company_name=c.company_name, greet_as=c.greet_as, status=c.status,
                priority=c.priority, sendable=bool(c.email) and c.status == "active",
                relevance_note=c.relevance_note,
                evidence=[ContactEvidenceOut(source_kind=e.source_kind, url=e.url, quote=e.quote,
                                      fetched_at=e.fetched_at) for e in ev]))  # fmt: skip
        return out

    @router.post("/x", response_model=XOut, operation_id="addFromX", dependencies=[Owner])
    def add_from_x(body: XIn, s: DB) -> XOut:
        from ia.discovery import xassist

        try:
            p = xassist.add_x(s, cfg, url=body.url, text=body.text, as_=body.as_,
                              company=body.company, name=body.name, website=body.website,
                              title=body.title, location=body.location)  # fmt: skip
        except xassist.XError as e:
            raise HTTPException(422, str(e)) from None
        return XOut(id=p.id, url=p.url, company_id=p.company_id, contact_id=p.contact_id,
                    opportunity_id=p.opportunity_id)  # fmt: skip

    def _dm(action: str, oid: int, s: Session, note: str | None = None) -> DmOut:
        from ia.discovery import xassist

        try:
            if action == "copy":
                text = xassist.copy_text(s, oid)
                return DmOut(id=oid, status=s.get(Outreach, oid).status, text=text)  # type: ignore[union-attr]
            if action == "sent":
                o = xassist.mark_sent(s, cfg, oid)
            else:
                o = xassist.mark_replied(s, oid, note)
        except xassist.XError as e:
            raise HTTPException(409, str(e)) from None
        return DmOut(id=o.id, status=o.status)

    @router.post("/outreach/{oid}/dm-copy", response_model=DmOut, operation_id="dmCopy",
                 dependencies=[Owner])  # fmt: skip
    def dm_copy(oid: int, s: DB) -> DmOut:
        return _dm("copy", oid, s)

    @router.post("/outreach/{oid}/dm-sent", response_model=DmOut, operation_id="dmSent",
                 dependencies=[Owner])  # fmt: skip
    def dm_sent(oid: int, s: DB) -> DmOut:
        return _dm("sent", oid, s)

    @router.post("/outreach/{oid}/dm-reply", response_model=DmOut, operation_id="dmReply",
                 dependencies=[Owner])  # fmt: skip
    def dm_reply(oid: int, body: DmIn, s: DB) -> DmOut:
        return _dm("reply", oid, s, body.note)

    @router.get("/x-founders", response_model=XFounders, operation_id="listXFounders")
    def x_founders(s: DB) -> XFounders:
        from ia.discovery import xfounders

        return XFounders.model_validate(xfounders.listing(s, cfg))

    @router.post("/x-founders/{company_id}/sent", response_model=DmOut,
                 operation_id="xFounderSent", dependencies=[Owner])  # fmt: skip
    def x_founder_sent(company_id: str, body: XFounderSentIn, s: DB) -> DmOut:
        from ia.discovery import xassist, xfounders

        try:
            o = xfounders.mark_sent(s, company_id, body.founder)
        except xassist.XError as e:
            raise HTTPException(409, str(e)) from None
        return DmOut(id=o.id, status=o.status)

    @router.get("/today/extra", response_model=TodayExtra, operation_id="getTodayExtra")
    def today_extra(s: DB) -> TodayExtra:
        from ia.discovery import needs_contact
        from ia.discovery import settings as dsettings
        from ia.outreach import approvals, compose, gmail

        run = s.scalar(select(DailyRun).order_by(DailyRun.run_date.desc()).limit(1))
        left = gmail.token_days_left(cfg)
        days = None if left is None else max(0, int(left + 0.999))
        warn = gmail.token_warning(cfg)  # from day 6 of a Testing-mode token
        dms = []
        for o in s.scalars(select(Outreach).where(Outreach.kind == "x_dm",
                                                  Outreach.status.in_(("READY", "DRAFTED")))):
            d = compose.last_draft(s, o.id)
            dms.append(DmOut(id=o.id, status=o.status, text=d.body if d else None,
                             warnings=compose.style_warnings(s, cfg, d) if d else []))  # fmt: skip
        counts: dict[str, int] = {}
        for (b,) in s.execute(select(DiscoveredCompany.location_bucket).where(
                DiscoveredCompany.hidden.is_(False))):  # fmt: skip
            counts[b] = counts.get(b, 0) + 1
        names = len(s.scalars(select(Contact.id).where(Contact.origin == "auto",
                                                       Contact.email.is_(None))).all())
        return TodayExtra(
            daily=DailyOut(run_date=run.run_date, status=run.status, finished_at=run.finished_at,
                           batch_id=run.batch_id, summary=json.loads(run.summary_json))
            if run else None,
            poller=PollerOut(enabled=(a := approvals.settings(cfg))["enabled"],
                             every_s=a["poll_seconds"], **(approvals.read_heartbeat(cfg)
                                                           or {"at": None, "ok": None,
                                                               "error": None})),
            gmail_days_left=days, gmail_warning=warn, dms_to_send=dms, discovered=counts,
            proposed_names=names,
            needs_contact=[NeedsContact(**x) for x in
                           needs_contact.top(s, cfg, dsettings.load(cfg))])  # fmt: skip

    return router
