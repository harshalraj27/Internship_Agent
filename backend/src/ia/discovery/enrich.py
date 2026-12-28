"""For companies discovery knows about: store their pages (YC page, website, careers/contact)
and probe for a job board once. Each step is skipped when already done, so re-runs are cheap.

Requests come first and writes last, then a commit: the write lock is not held while waiting. A
company's site pages, probe result and "tried" marker are committed together, so a run that
stops halfway tries that company again in full.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.config import Config
from ia.core.models import Company, CompanyPage, DiscoveredCompany, DiscoveryFetch, utcnow
from ia.discovery import fit, probe, registry, sitepages
from ia.opportunities import companies, pages

RETRY_PAGES_DAYS = 30
READ_ORDER = {"INDIA": 0, "ABROAD_ONSITE": 2}  # remote or unknown: 1 (decision 039)


def enrich(session: Session, cfg: Config, http: httpx.Client, settings: dict[str, Any],
           *, only: list[str] | None = None,
           limit: int | None = None) -> dict[str, Any]:  # fmt: skip
    out: dict[str, Any] = {"pages": {"stored": 0, "failed": []}, "probed": 0, "boards": [],
                           "unverified": []}  # fmt: skip
    entries = companies.load(cfg)
    want = {e.id for e in entries if e.origin == "discovered"} | set(only or [])
    by_id = {e.id: e for e in entries}
    rows = session.scalars(
        select(DiscoveredCompany).where(DiscoveredCompany.company_id.in_(want))
        .order_by(DiscoveredCompany.first_seen_at, DiscoveredCompany.company_id)
    ).all()
    # India first, then best fit first. An unread company has no skills yet, so fit alone left
    # Indian companies behind for weeks.
    pos = {cid: i for i, cid in enumerate(fit.order(session))}
    rows = sorted(rows, key=lambda m: (READ_ORDER.get(m.location_bucket or "", 1),
                                       pos.get(m.company_id, len(pos))))  # fmt: skip
    since = utcnow() - timedelta(days=RETRY_PAGES_DAYS)
    recent = set(session.scalars(select(DiscoveryFetch.key).where(
        DiscoveryFetch.source == "pages", DiscoveryFetch.fetched_at >= since)))  # fmt: skip
    done = 0
    for m in rows:
        c = session.get(Company, m.company_id)
        if c is None or c.removed_at is not None:
            continue
        e = by_id.get(c.id)
        tried = c.id in recent
        need_yc = not tried and e is not None and not _have_pages(
            session, c.id, [p.url for p in e.public_pages])
        need_site = not tried and not sitepages.has_site_pages(session, c.id, m.website)
        noted = json.loads(m.probe_json or "{}")  # may hold only a portal note (listings.py)
        need_probe = "board" not in noted and c.origin == "discovered" and c.ats_kind is None
        if not (need_yc or need_site or need_probe):
            continue
        if limit is not None and done >= limit:
            out["left"] = out.get("left", 0) + 1
            continue
        done += 1
        if need_yc:
            r = pages.sync_yaml_pages(session, [e], http)
            out["pages"]["stored"] += len(r["stored"])
            out["pages"]["failed"] += r["failed"]
            session.commit()
        site = sitepages.read_site(c.name, m.website if need_site else None, http)
        res = None
        if need_probe and settings.get("probe", {}).get("enabled", True):
            res = probe.probe(c.name, m.website, site["links"], http, settings)
        out["pages"]["stored"] += len(sitepages.store_site(session, c, site))
        out["pages"]["failed"] += site["failed"]
        if need_yc or need_site:
            # Pages that failed are retried after RETRY_PAGES_DAYS, not every day.
            session.add(DiscoveryFetch(source="pages", key=c.id, status="ok"))
        if res is not None:
            m.probe_json = json.dumps({**noted, **res})
            out["probed"] += 1
            if res["unverified"]:
                out["unverified"].append(f"{c.id}: {', '.join(res['unverified'])}")
            b = res["board"]
            if b and registry.set_board(cfg, c.id, b["kind"], b["token"]):
                out["boards"].append(f"{c.id}: {b['kind']}:{b['token']} ({b['why']})")
                audit.record(session, actor="system", action="board_probe", entity_type="company",
                             entity_id=c.id, after=f"{b['kind']}:{b['token']}",
                             details={"why": b["why"]})  # fmt: skip
        session.commit()
    if out["boards"]:
        companies.sync_db(session, companies.load(cfg))
    return out


def _have_pages(session: Session, company_id: str, urls: list[str]) -> bool:
    if not urls:
        return True
    have = set(session.scalars(select(CompanyPage.url).where(
        CompanyPage.company_id == company_id, CompanyPage.url.in_(urls))))  # fmt: skip
    return have >= set(urls)
