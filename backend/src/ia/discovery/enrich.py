"""For companies discovery knows about: store their pages (YC page, website, careers/contact)
and probe for a job board once. Each step is skipped when already done, so re-runs are cheap.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.config import Config
from ia.core.models import Company, DiscoveredCompany
from ia.discovery import probe, registry, sitepages
from ia.opportunities import companies, pages


def enrich(session: Session, cfg: Config, http: httpx.Client, settings: dict[str, Any],
           *, only: list[str] | None = None,
           limit: int | None = None) -> dict[str, Any]:  # fmt: skip
    out: dict[str, Any] = {"pages": {"stored": 0, "failed": []}, "probed": 0, "boards": [],
                           "unverified": []}  # fmt: skip
    entries = companies.load(cfg)
    want = {e.id for e in entries if e.origin == "discovered"} | set(only or [])
    yc_pages = pages.sync_yaml_pages(session, [e for e in entries if e.id in want], http)
    out["pages"]["stored"] += len(yc_pages["stored"])
    out["pages"]["failed"] += yc_pages["failed"]
    rows = session.scalars(
        select(DiscoveredCompany).where(DiscoveredCompany.company_id.in_(want))
    ).all()
    done = 0
    for m in rows:
        if limit is not None and done >= limit:
            break
        c = session.get(Company, m.company_id)
        if c is None or c.removed_at is not None:
            continue
        need_site = not sitepages.has_site_pages(session, c.id, m.website)
        need_probe = m.probe_json is None and c.origin == "discovered"
        if not (need_site or need_probe):
            continue
        done += 1
        links: list[str] = []
        if need_site:
            r = sitepages.fetch_site(session, c.id, http)
            out["pages"]["stored"] += len(r["stored"])
            out["pages"]["failed"] += r["failed"]
            links = r["links"]
        if need_probe and settings.get("probe", {}).get("enabled", True):
            res = probe.probe(c.name, m.website, links, http, settings)
            m.probe_json = json.dumps(res)
            out["probed"] += 1
            if res["unverified"]:
                out["unverified"].append(f"{c.id}: {', '.join(res['unverified'])}")
            b = res["board"]
            if b and registry.set_board(cfg, c.id, b["kind"], b["token"]):
                out["boards"].append(f"{c.id}: {b['kind']}:{b['token']} ({b['why']})")
                audit.record(session, actor="system", action="board_probe", entity_type="company",
                             entity_id=c.id, after=f"{b['kind']}:{b['token']}",
                             details={"why": b["why"]})  # fmt: skip
        session.flush()
    if out["boards"]:
        companies.sync_db(session, companies.load(cfg))
    return out
