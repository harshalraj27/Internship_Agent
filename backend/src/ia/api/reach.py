"""Step 8 API (decision 028): the opportunity map (fit x reachability counts, and the companies
in one cell), a company's "why it fits" breakdown with its reachability ladder, and the owner's
alumni tick. Read-only except the tick; nothing here queues or sends anything."""

from collections import Counter
from collections.abc import Iterator
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.models import Company, CompanyState, CompanyTarget, Project, utcnow
from ia.discovery import favicons, fit, reach, snooze
from ia.discovery import settings as dsettings
from ia.outreach import queue

SIGNALS = ("ft_roles_india", "india_presence", "intern_history", "skill_overlap")


class MapCell(BaseModel):
    fit: int
    reach: int
    count: int


class MapFacet(BaseModel):
    value: str
    count: int


class MapOut(BaseModel):
    cells: list[MapCell]
    total: int
    zones: dict[str, int]  # email_now | find_person | skip | ignore
    domains: list[MapFacet]  # before the domain filter
    locations: list[MapFacet]  # before the location filter
    excluded: dict[str, int]  # contacted / snoozed, not on the map
    fit_zone: int
    reach_zone: int
    levels: dict[int, str]


class MapCompany(BaseModel):
    id: str
    name: str
    fit: int
    reach: int
    domain: str | None
    location: str | None
    skills: list[str]
    one_liner: str | None
    alumni: bool
    icon: bool = False  # a cached favicon exists (GET /companies/{id}/favicon)


class SkillChip(BaseModel):
    skill: str
    projects: list[str]  # projects with a CONFIRMED claim tagged with this skill
    project_names: list[str]


class IitFounder(BaseModel):
    value: str  # "IIT Roorkee" | "IIT"
    quote: str  # verbatim, from `url`
    url: str


class FitSignal(BaseModel):
    key: str
    value: float  # 0..1
    weight: float
    note: str | None


class RungOut(BaseModel):
    key: str
    label: str
    ok: bool
    detail: str | None
    url: str | None


class FitOut(BaseModel):
    fit: int
    domain: str | None
    domain_target: bool
    domain_quote: str | None
    skills: list[SkillChip]  # matched, best first; only the first fit.MAX_SKILLS count
    skills_found: int
    signals: list[FitSignal]
    reach: int
    reach_label: str
    rungs: list[RungOut]
    zone: str
    iit: IitFounder | None  # found on a public page; the alumni tick below is the owner's
    alumni: bool
    alumni_note: str | None
    snoozed_until: str | None
    snooze_followups: bool
    snooze_reason: str | None
    icon: bool  # a cached favicon exists


class SnoozeIn(BaseModel):
    until: date
    reason: str
    pause_followups: bool = False


class AlumniIn(BaseModel):
    alumni: bool
    note: str | None = None


def make_router(cfg: Config) -> APIRouter:
    router = APIRouter(tags=["reach"])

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

    def items(s: Session) -> tuple[list[reach.MapItem], dict[str, int]]:
        today = queue.local_day_start(cfg).date()
        return reach.map_items(s, cfg, dsettings.load(cfg), today)

    def keep(i: reach.MapItem, domain: str | None, location: str | None) -> bool:
        return (not domain or (i.domain or "unclassified") == domain) and (
            not location or (i.location or "unknown") == location)

    @router.get("/map", response_model=MapOut, operation_id="getOpportunityMap")
    def get_map(s: DB, domain: str | None = None, location: str | None = None) -> MapOut:
        """Counts per (fit, reachability) for speculative companies not yet contacted, hidden or
        snoozed. Each facet's counts ignore its own filter, so you can switch between values."""
        all_items, excluded = items(s)
        shown = [i for i in all_items if keep(i, domain, location)]
        cells = Counter((i.fit, i.reach) for i in shown)
        zones = Counter(reach.zone(i.fit, i.reach) for i in shown)
        doms = Counter(i.domain or "unclassified" for i in all_items if keep(i, None, location))
        locs = Counter(i.location or "unknown" for i in all_items if keep(i, domain, None))
        return MapOut(
            cells=[MapCell(fit=f, reach=r, count=n) for (f, r), n in sorted(cells.items())],
            total=len(shown), zones={z: zones.get(z, 0) for z in
                                     ("email_now", "find_person", "skip", "ignore")},
            domains=[MapFacet(value=k, count=v) for k, v in doms.most_common()],
            locations=[MapFacet(value=k, count=v) for k, v in locs.most_common()],
            excluded=excluded, fit_zone=reach.FIT_ZONE, reach_zone=reach.REACH_ZONE,
            levels=reach.LEVEL_LABEL,
        )  # fmt: skip

    @router.get("/map/companies", response_model=list[MapCompany],
                operation_id="listMapCompanies")  # fmt: skip
    def map_companies(s: DB, fit_min: int = 0, fit_max: int = 4, reach_min: int = 0,
                      reach_max: int = 4, domain: str | None = None,
                      location: str | None = None, limit: int = 200,
                      ) -> list[MapCompany]:  # fmt: skip
        """The companies in a cell (or a zone: give a range), most skills first."""
        all_items, _ = items(s)
        rows = [i for i in all_items if fit_min <= i.fit <= fit_max
                and reach_min <= i.reach <= reach_max and keep(i, domain, location)]  # fmt: skip
        rows.sort(key=lambda i: (-i.fit, -i.reach, -len(i.skills), i.name.lower()))
        idx = favicons.read_index(cfg)
        return [MapCompany(**vars(i), icon=bool(idx.get(i.id, {}).get("file")))
                for i in rows[: max(1, min(limit, 500))]]  # fmt: skip

    @router.get("/companies/{company_id}/favicon", operation_id="getCompanyFavicon",
                response_class=FileResponse)  # fmt: skip
    def company_favicon(company_id: str) -> FileResponse:
        """The cached icon (`ia favicons` fetches them). Never fetches anything itself."""
        got = favicons.cached(cfg, company_id)
        if got is None:
            raise HTTPException(404, "no cached icon")
        path, mime = got
        return FileResponse(path, media_type=mime, headers={
            "Cache-Control": "max-age=86400", "X-Content-Type-Options": "nosniff"})

    @router.get("/companies/{company_id}/fit", response_model=FitOut, operation_id="getCompanyFit")
    def company_fit(company_id: str, s: DB) -> FitOut:
        """Why a company fits (domain, matched skills tied to confirmed work, the scout signals)
        and how you could reach it."""
        c = s.get(Company, company_id)
        if c is None:
            raise HTTPException(404, f"no company {company_id}")
        t = s.get(CompanyTarget, company_id)
        sig = fit.signals(t) if t else {}
        dom = sig.get("_domain", {})
        so = sig.get("skill_overlap", {})
        matched = list(so.get("matched", []))
        proj = reach.skill_projects(s, matched)
        names = {p.id: p.name for p in s.scalars(select(Project))}
        chips = sorted((SkillChip(skill=k, projects=v,
                                  project_names=[names.get(p, p) for p in v])
                        for k, v in proj.items()),
                       key=lambda x: (not x.projects, x.skill))  # fmt: skip
        r = reach.compute(s, cfg, c, dsettings.load(cfg))
        f = reach.fit_of(t) if t else 0
        st = reach.state(s, company_id)
        return FitOut(
            fit=f, domain=dom.get("value"), domain_target=bool(dom.get("target")),
            domain_quote=dom.get("quote"), skills=chips,
            skills_found=len(so.get("found", [])),
            signals=[FitSignal(key=k, value=float(sig[k].get("value") or 0),
                               weight=float(sig[k].get("weight") or 0), note=sig[k].get("note"))
                     for k in SIGNALS if isinstance(sig.get(k), dict)],
            reach=r.level, reach_label=reach.LEVEL_LABEL[r.level],
            rungs=[RungOut(**vars(x)) for x in r.rungs], zone=reach.zone(f, r.level),
            iit=sig.get("_iit"),
            alumni=bool(st and st.alumni), alumni_note=st.alumni_note if st else None,
            snoozed_until=st.snoozed_until.isoformat() if st and st.snoozed_until else None,
            snooze_followups=bool(st and st.snoozed_until and st.snooze_followups),
            snooze_reason=st.snooze_reason if st and st.snoozed_until else None,
            icon=favicons.cached(cfg, company_id) is not None,
        )  # fmt: skip

    @router.post("/companies/{company_id}/alumni", response_model=FitOut,
                 operation_id="setCompanyAlumni",
                 dependencies=[Depends(owner_request)])  # fmt: skip
    def set_alumni(company_id: str, body: AlumniIn, s: DB) -> FitOut:
        """Owner tick: you know an alumnus there. Shown beside the ladder; never changes it."""
        if s.get(Company, company_id) is None:
            raise HTTPException(404, f"no company {company_id}")
        st = s.get(CompanyState, company_id) or CompanyState(company_id=company_id)
        before = bool(st.alumni)
        st.alumni = body.alumni
        st.alumni_note = (body.note or "").strip() or None if body.alumni else None
        st.updated_at = utcnow()
        s.add(st)
        audit.record(s, actor="owner", action="company_alumni", entity_type="company",
                     entity_id=company_id, before=str(before), after=str(body.alumni))  # fmt: skip
        s.flush()
        return company_fit(company_id, s)

    @router.post("/companies/{company_id}/snooze", response_model=FitOut,
                 operation_id="snoozeCompany",
                 dependencies=[Depends(owner_request)])  # fmt: skip
    def snooze_company(company_id: str, body: SnoozeIn, s: DB) -> FitOut:
        """Owner: `ia daily` skips the company until `until`; it leaves the map and "Needs a
        contact". With pause_followups, due follow-ups to it wait until then."""
        try:
            snooze.snooze(s, company_id, until=body.until, reason=body.reason,
                          today=queue.local_day_start(cfg).date(),
                          pause_followups=body.pause_followups)  # fmt: skip
        except snooze.SnoozeError as e:
            raise HTTPException(404 if "no company" in str(e) else 422, str(e)) from None
        s.flush()
        return company_fit(company_id, s)

    @router.post("/companies/{company_id}/unsnooze", response_model=FitOut,
                 operation_id="unsnoozeCompany",
                 dependencies=[Depends(owner_request)])  # fmt: skip
    def unsnooze_company(company_id: str, s: DB) -> FitOut:
        if s.get(Company, company_id) is None:
            raise HTTPException(404, f"no company {company_id}")
        snooze.wake(s, company_id)
        s.flush()
        return company_fit(company_id, s)

    return router
