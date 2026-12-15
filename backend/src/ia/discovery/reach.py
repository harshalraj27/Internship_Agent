"""Reachability (decision 028): how you could reach a company, as a fixed ladder, and the
opportunity map that puts it against fit. Deterministic; reads local data only (the founders'
X / LinkedIn links come from YC pages and are never fetched).

Levels, best first. "Usable" is what `ia daily` requires (daily.good_contacts: active, has an
address, not in cooldown, not low priority):
  4  a usable address you added yourself
  3  a usable found address to a person or a hiring inbox (priority <= PERSON_MAX)
  2  a usable found general inbox (hello@, team@, contact@, info@, other)
  1  no usable address, but a way in: a founder's X or LinkedIn link, a low-priority inbox,
     an approved careers page, or a company GitHub
  0  nothing yet
The alumni tick (CompanyState.alumni) is shown beside the ladder and never changes the level.

Map zones (owner, 2026-12-14): "email now" = fit >= 3 and level >= 2; "find a person" =
fit >= 3 and level < 2. The map only displays; `ia daily` keeps its own gates.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import (
    Claim,
    ClaimSkill,
    Company,
    CompanyPage,
    CompanyState,
    CompanyTarget,
    Contact,
    DiscoveredCompany,
)
from ia.discovery import daily, fit

PERSON_MAX = 30  # contacts.priority: founder_named 10, founders 20, careers/jobs/hiring/talent 30
FIT_ZONE = 3
REACH_ZONE = 2
LEVEL_LABEL = {
    4: "Address you added",
    3: "Person or hiring address",
    2: "General inbox",
    1: "A way in, no address",
    0: "Nothing yet",
}


@dataclass
class Rung:
    key: str
    label: str
    ok: bool
    detail: str | None = None
    url: str | None = None


@dataclass
class Reach:
    level: int
    rungs: list[Rung] = field(default_factory=list)


def fit_of(t: CompanyTarget) -> int:
    """0-4: 1 if the domain is a target, plus matched skills up to fit.MAX_SKILLS."""
    domain, skills = fit.points(fit.signals(t))
    return domain + skills


def zone(fit_value: int, level: int) -> str:
    if fit_value >= FIT_ZONE:
        return "email_now" if level >= REACH_ZONE else "find_person"
    return "skip" if level >= REACH_ZONE else "ignore"


def links(dc: DiscoveredCompany | None) -> dict[str, Any]:
    if dc is None or not dc.links_json:
        return {}
    try:
        d = json.loads(dc.links_json)
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def _founder_link(lk: dict[str, Any]) -> tuple[str, str] | None:
    """(who, url) for the first founder with an X or LinkedIn link."""
    for f in lk.get("founders") or []:
        ls = f.get("links") if isinstance(f, dict) else None
        if isinstance(ls, dict):
            for k in ("x", "linkedin"):
                if ls.get(k):
                    return f"{f.get('name', 'founder')} on {'X' if k == 'x' else 'LinkedIn'}", ls[k]
    return None


def compute(session: Session, cfg: Config, c: Company, settings: dict[str, Any], *,
            dc: DiscoveredCompany | None = None, careers: str | None | bool = False,
            contacts: list[Contact] | None = None) -> Reach:  # fmt: skip
    """The ladder for one company. Pass `dc`, `careers`, `contacts` when computing many at once
    (the map) to avoid one query each; `contacts` = its active contacts with an address;
    `careers` = the approved careers page's URL or None. Only an APPROVED careers page counts:
    `companies.careers_url` is filled for almost every company and was never checked."""
    if dc is None:
        dc = session.get(DiscoveredCompany, c.id)
    if careers is False:
        careers = careers_pages(session, c.id).get(c.id)
    has_any = contacts is None or bool(contacts)
    good = daily.good_contacts(session, cfg, c.id, settings) if has_any else []
    owner = [x for x in good if x.origin == "owner"]
    person = [x for x in good if x.origin != "owner" and (x.priority or 0) <= PERSON_MAX]
    general = [x for x in good if x.origin != "owner" and (x.priority or 0) > PERSON_MAX]
    if contacts is None:
        contacts = list(session.scalars(select(Contact).where(
            Contact.company_id == c.id, Contact.status == "active",
            Contact.email.is_not(None))))  # fmt: skip
    good_ids = {x.id for x in good}
    low = [x for x in contacts if x.id not in good_ids]
    lk = links(dc)
    founder = _founder_link(lk)
    co = lk.get("company")
    github = co.get("github") if isinstance(co, dict) else None

    def who(xs: list[Contact]) -> str | None:
        return ", ".join(f"{x.name} <{x.email}>" for x in xs[:2]) or None

    rungs = [
        Rung("owner", LEVEL_LABEL[4], bool(owner), who(owner)),
        Rung("person", LEVEL_LABEL[3], bool(person), who(person)),
        Rung("general", LEVEL_LABEL[2], bool(general), who(general)),
        Rung("founder", "Founder on X or LinkedIn", founder is not None,
             founder[0] if founder else None, founder[1] if founder else None),
        Rung("low_inbox", "Low-priority or paused address", bool(low),
             f"{len(low)} not used by ia daily (cooldown or low priority)" if low else None),
        Rung("careers", "Approved careers page", bool(careers), None,
             careers if isinstance(careers, str) else None),
        Rung("github", "Open-source repo", bool(github), None, github),
    ]  # fmt: skip
    if owner:
        level = 4
    elif person:
        level = 3
    elif general:
        level = 2
    elif founder or low or careers or github:
        level = 1
    else:
        level = 0
    return Reach(level, rungs)


def careers_pages(session: Session, company_id: str | None = None) -> dict[str, str]:
    """company id -> URL of an approved careers page."""
    q = select(CompanyPage.company_id, CompanyPage.url).where(
        CompanyPage.kind == "careers", CompanyPage.status == "approved")
    if company_id is not None:
        q = q.where(CompanyPage.company_id == company_id)
    return {cid: url for cid, url in session.execute(q)}


def skill_projects(session: Session, skills: list[str]) -> dict[str, list[str]]:
    """Matched skill -> projects with a CONFIRMED claim tagged with it. Unconfirmed claims never
    show up here, so a chip links only to work the owner confirmed."""
    out: dict[str, set[str]] = {s: set() for s in skills}
    if skills:
        rows = session.execute(
            select(ClaimSkill.skill, Claim.project_id)
            .join(Claim, Claim.id == ClaimSkill.claim_id)
            .where(Claim.status == "CONFIRMED",
                   ClaimSkill.skill.in_([s.lower() for s in skills])))  # fmt: skip
        lower = {s.lower(): s for s in skills}
        for sk, pid in rows:
            if pid:
                out[lower[sk]].add(pid)
    return {k: sorted(v) for k, v in out.items()}


def state(session: Session, company_id: str) -> CompanyState | None:
    return session.get(CompanyState, company_id)


def snoozed(st: CompanyState | None, today: date) -> bool:
    return bool(st and st.snoozed_until and st.snoozed_until >= today)


@dataclass
class MapItem:
    id: str
    name: str
    fit: int
    reach: int
    domain: str | None
    location: str | None
    skills: list[str]
    one_liner: str | None
    alumni: bool


def map_items(session: Session, cfg: Config, settings: dict[str, Any], today: date,
              ) -> tuple[list[MapItem], dict[str, int]]:  # fmt: skip
    """Every speculative company not contacted, hidden, removed or snoozed, with fit and level.
    Returns (items, excluded counts)."""
    done = daily.contacted_companies(session)
    states = {s.company_id: s for s in session.scalars(select(CompanyState))}
    dcs = {d.company_id: d for d in session.scalars(select(DiscoveredCompany))}
    careers = careers_pages(session)
    by_company: dict[str, list[Contact]] = defaultdict(list)
    for x in session.scalars(select(Contact).where(Contact.status == "active",
                                                   Contact.email.is_not(None))):  # fmt: skip
        if x.company_id:
            by_company[x.company_id].append(x)
    rows = session.execute(select(CompanyTarget, Company).join(
        Company, Company.id == CompanyTarget.company_id).where(
        CompanyTarget.flag == "speculative", Company.removed_at.is_(None))).all()  # fmt: skip
    items: list[MapItem] = []
    excluded = {"contacted": 0, "snoozed": 0}
    for t, c in rows:
        if c.id.lower() in done or c.name.lower() in done:
            excluded["contacted"] += 1
            continue
        st = states.get(c.id)
        if snoozed(st, today):
            excluded["snoozed"] += 1
            continue
        dc = dcs.get(c.id)
        r = compute(session, cfg, c, settings, dc=dc,
                    careers=careers.get(c.id),
                    contacts=by_company.get(c.id, []))  # fmt: skip
        sig = fit.signals(t)
        items.append(MapItem(
            id=c.id, name=c.name, fit=fit_of(t), reach=r.level,
            domain=sig.get("_domain", {}).get("value"),
            location=dc.location_bucket if dc else None,
            skills=sig.get("skill_overlap", {}).get("matched", []),
            one_liner=dc.one_liner if dc else None, alumni=bool(st and st.alumni)))  # fmt: skip
    return items, excluded
