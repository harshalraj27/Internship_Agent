"""A public list of open internships, used in two ways (decision 032):

1. Its links name companies' job boards. Each new board goes to the registry, and `ia scout`
   reads the whole board every day: the full descriptions, and roles the list does not have.
2. A job on no board we can scan is read from its own page, if robots.txt allows it and there is
   no bot check. When the page can't be read, the job is kept without a description only if it is
   in India or remote; elsewhere it is counted, not stored.

The list is data: titles and links are used, nothing in it is an instruction.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import timedelta
from typing import Any
from urllib.parse import unquote, urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import (
    Company,
    DiscoveredCompany,
    DiscoveryFetch,
    Opportunity,
    OpportunitySource,
    utcnow,
)
from ia.discovery import fetchcache, registry
from ia.opportunities import boards, companies, dates, roles, scout, sources, web

SOURCE = "listing"
TRIED = "listing_page"  # pages that gave nothing are not read again for RETRY_DAYS
RETRY_DAYS = 14
_BOARD = [
    ("greenhouse", r"(?:boards|job-boards)\.greenhouse\.io/(?:embed/job_app\?(?:.*&)?for=)?"
                   r"([A-Za-z0-9._-]+)"),
    ("lever", r"jobs\.lever\.co/([A-Za-z0-9._-]+)"),
    ("ashby", r"jobs\.ashbyhq\.com/([A-Za-z0-9._%-]+)"),
    ("oracle", r"https://([a-z0-9.-]+\.oraclecloud\.com)/.*?/sites/([A-Za-z0-9_-]+)"),
]  # fmt: skip


def board_of(url: str) -> tuple[str, str] | None:
    """(kind, token) of the board a job URL belongs to, if we can scan it."""
    for kind, pat in _BOARD:
        if m := re.search(pat, url):
            token = "/".join(m.groups()) if kind == "oracle" else unquote(m[1])
            try:
                companies.Ats(kind=kind, token=token)  # type: ignore[arg-type]
            except ValueError:
                return None
            return None if token == "embed" else (kind, token)
    return None


def wanted(row: dict[str, Any], st: dict[str, Any]) -> bool:
    """In the owner's fields and season, and open to undergraduates."""
    return bool(
        row.get("active") and row.get("is_visible", True)
        and row.get("category") in st["categories"]
        and set(row.get("terms") or ["N/A"]) & set(st["terms"])
        and (not row.get("degrees") or st["degree"] in row["degrees"])
        and str(row.get("url", "")).startswith("https://")
        and row.get("company_name") and row.get("title")
    )  # fmt: skip


def _add_boards(session: Session, cfg: Config, found: dict[tuple[str, str], tuple[str, str]],
                source: str) -> list[str]:  # fmt: skip
    """found: {(kind, token): (company name, link)}. Adds companies and boards not known yet."""
    known = {(e.ats.kind, e.ats.token.lower()) for e in companies.load(cfg) if e.ats}
    has = {c.lower() for c in session.scalars(select(Company.name).where(
        Company.ats_kind.is_not(None), Company.removed_at.is_(None)))}  # fmt: skip
    pick: dict[str, tuple[str, str, str, str]] = {}
    for (kind, token), (name, link) in found.items():
        # One board per company: a second one would need a second registry entry.
        if (kind, token.lower()) in known or name.lower() in has or name.lower() in pick:
            continue
        known.add((kind, token.lower()))
        pick[name.lower()] = (name, kind, token, link)
    if not pick:
        return []
    registry.add(session, cfg, [registry.Found(name=n, source=source, link=link, is_hiring=True)
                                for n, _, _, link in pick.values()])  # fmt: skip
    ids = {}
    for n, kind, token, _ in pick.values():
        if cid := registry.existing_id(session, n):
            ids[cid] = (kind, token)
    changed = registry.set_boards(cfg, ids)
    companies.sync_db(session, companies.load(cfg))
    return changed


def seed(session: Session, cfg: Config, settings: dict[str, Any]) -> list[str]:
    found = {(b["kind"], b["token"]): (b["name"], b["url"])
             for b in settings.get("seed_boards", [])}  # fmt: skip
    return _add_boards(session, cfg, found, "seed") if found else []


def _india_or_remote(loc: str) -> bool:
    return roles.is_india(loc) or roles.is_remote_unspecified(loc)


def discover(session: Session, cfg: Config, http: httpx.Client, settings: dict[str, Any], *,
             day: str) -> dict[str, Any]:  # fmt: skip
    out: dict[str, Any] = {"seeded": seed(session, cfg, settings)}
    session.commit()
    st = settings.get("listings", {})
    if not st.get("enabled"):
        return {**out, "status": "off"}
    last = fetchcache.last_ok(session, SOURCE)
    if last is not None and last.key == day:
        return {**out, "status": "already read today"}
    got = fetchcache.fetch(session, cfg, http, source=SOURCE, key=day, url=st["url"], keep=False)
    if got.raw is None:
        return {**out, "status": f"error: {got.row.error}"}
    try:
        rows = [r for r in json.loads(got.raw) if wanted(r, st)]
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        got.row.status, got.row.error = "error", f"unexpected format: {e!r}"[:300]
        return {**out, "status": got.row.error}
    got.row.item_count = len(rows)

    found: dict[tuple[str, str], tuple[str, str]] = {}
    direct = []
    for r in rows:
        b = board_of(r["url"])
        if b:
            found.setdefault(b, (r["company_name"], r["url"]))
        else:
            direct.append(r)
    out["boards"] = len(_add_boards(session, cfg, found, "listings"))
    session.commit()
    out["status"], out["rows"] = got.status, len(rows)
    out["jobs"] = _direct_jobs(session, cfg, http, st, direct)
    return out


def _direct_jobs(session: Session, cfg: Config, http: httpx.Client, st: dict[str, Any],
                 rows: list[dict[str, Any]]) -> dict[str, int]:  # fmt: skip
    """Jobs with no board to scan: read each page once, newest first, India and remote first."""
    n: Counter[str] = Counter()
    robots = web.Robots(http)
    known = {s.external_id: s.opportunity_id for s in session.scalars(
        select(OpportunitySource).where(OpportunitySource.source == SOURCE))}  # fmt: skip
    listed = {str(r["id"]) for r in rows}
    tried = set(session.scalars(select(DiscoveryFetch.key).where(
        DiscoveryFetch.source == TRIED,
        DiscoveryFetch.fetched_at >= utcnow() - timedelta(days=RETRY_DAYS))))  # fmt: skip
    useless = []
    for ext, oid in known.items():
        opp = session.get(Opportunity, oid)
        if ext not in listed and opp is not None and opp.company_id:
            n["closed"] += len(scout.close_missing(session, opp.company_id, SOURCE, listed))
    session.commit()

    def key(r: dict[str, Any]) -> tuple[bool, float]:
        return not _india_or_remote(" | ".join(r.get("locations") or [])), -r.get("date_posted", 0)

    budget = int(st.get("pages_per_run", 60))
    keep: list[tuple[dict[str, Any], str, web.JobPage]] = []
    for r in sorted(rows, key=key):  # requests only; everything is written together below
        loc = " | ".join(r.get("locations") or [])
        if str(r["id"]) in known or str(r["id"]) in tried:
            continue
        if scout.prefilter(boards.Posting(SOURCE, str(r["id"]), r["title"], loc, r["url"])):
            n["not relevant"] += 1
            continue
        kind, host = sources.portal_kind(r["url"]), urlsplit(r["url"]).netloc.lower()
        page = web.JobPage("blocked", r["url"])
        if kind not in sources.MANUAL and not any(
                host == h or host.endswith("." + h) for h in scout.BLOCKED_HOSTS):  # fmt: skip
            if budget <= 0:
                n["left for the next run"] += 1
                continue
            budget -= 1
            if robots.allowed(r["url"]):
                page = web.fetch_job(r["url"], http)
        n[f"page {page.status}"] += 1
        if page.status in ("gone", "error") or (page.status != "ok" and not _india_or_remote(loc)):
            n["not stored"] += 1
            useless.append(str(r["id"]))
            continue
        keep.append((r, kind, page))

    session.add_all(DiscoveryFetch(source=TRIED, key=i[:64], status="ok") for i in useless)
    new = {r["company_name"]: r["url"] for r, _, _ in keep
           if registry.existing_id(session, r["company_name"]) is None}  # fmt: skip
    if new:
        registry.add(session, cfg, [
            registry.Found(name=c, source="listings", link=u, is_hiring=True)
            for c, u in new.items()])  # fmt: skip
    for r, kind, page in keep:
        cid = registry.existing_id(session, r["company_name"])
        if page.status != "ok":
            _note_portal(session, cid, kind, r["url"], page.status)
        scout.upsert(session, cfg, source=SOURCE, external_id=str(r["id"]), company_id=cid,
                     company_name=r["company_name"], title=r["title"],
                     location=" | ".join(r.get("locations") or []), url=r["url"],
                     text=page.text if page.status == "ok" else "",
                     posted_on=dates.parse(page.posted) or dates.parse(r.get("date_posted")),
                     deadline=dates.parse(page.deadline))  # fmt: skip
        n["stored"] += 1
    session.commit()
    return dict(n)


def _note_portal(session: Session, cid: str | None, kind: str, url: str, status: str) -> None:
    """A portal we may not read is shown in the registry, so the owner knows to open it."""
    m = session.get(DiscoveredCompany, cid) if cid else None
    if m is not None:
        m.probe_json = json.dumps({**json.loads(m.probe_json or "{}"), "portal": {
            "kind": kind, "host": urlsplit(url).netloc.lower(),
            "state": "manual" if status == "blocked" else "unsupported",
            "detail": sources.MANUAL.get(
                kind, "the page has no readable description, or does not allow automated readers"),
        }})  # fmt: skip
