"""yc-oss (github.com/yc-oss/api): a public, daily-updated JSON mirror of the YC directory.
all.json, weekly. Every active company that passes the filters in discovery.yaml is a candidate;
isHiring is never a gate (it only adds a few score points, rank.py).
The data is a mirror and can lag; each company's YC page is fetched directly afterwards."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.discovery import buckets, fetchcache, registry


def _has(hay: str, term: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", hay) is not None


def keep(c: dict[str, Any], settings: dict[str, Any]) -> str | None:
    """None if kept, else why not."""
    y = settings.get("yc", {})
    if c.get("status") not in y.get("status", ["Active"]):
        return f"status {c.get('status')}"
    lo, hi = y.get("team_size", [0, 10**9])
    ts = c.get("team_size")
    if isinstance(ts, int) and not lo <= ts <= hi:
        return f"team size {ts}"
    hay = " | ".join([*(c.get("tags") or []), *(c.get("industries") or []),
                      c.get("industry") or "", c.get("subindustry") or ""]).lower()  # fmt: skip
    terms = [t.lower() for t in y.get("tags_any", [])]
    if terms and not any(_has(hay, t) for t in terms):
        return "tags"
    return None


def to_found(c: dict[str, Any], settings: dict[str, Any]) -> registry.Found:
    b, _ = buckets.bucket(c.get("all_locations") or "", c.get("regions") or [], settings)
    return registry.Found(
        name=(c.get("name") or "").strip(), source="yc_oss", website=c.get("website"),
        yc_page=c.get("url"), yc_slug=c.get("slug"), yc_batch=c.get("batch"),
        team_size=c.get("team_size") if isinstance(c.get("team_size"), int) else None,
        locations=" | ".join([c.get("all_locations") or "", *(c.get("regions") or [])]),
        location_bucket=b, one_liner=c.get("one_liner"),
        description=(c.get("long_description") or "")[:4000] or None,
        tags=[*(c.get("tags") or []), *(c.get("industries") or [])],
        is_hiring=bool(c.get("isHiring")),
    )  # fmt: skip


def parse(raw: bytes, settings: dict[str, Any]) -> tuple[list[registry.Found], dict[str, int]]:
    data = json.loads(raw)
    kept: list[registry.Found] = []
    why: dict[str, int] = {}
    for c in data:
        reason = keep(c, settings)
        if reason:
            k = reason.split(" ")[0]
            why[k] = why.get(k, 0) + 1
            continue
        if (c.get("name") or "").strip():
            kept.append(to_found(c, settings))
    return kept, why


def discover(session: Session, cfg: Config, http: httpx.Client, settings: dict[str, Any],
             *, day: str, refresh_all: bool = False) -> dict[str, Any]:  # fmt: skip
    """Fetch all.json when due. An unchanged file adds nothing."""
    y = settings["yc"]
    out: dict[str, Any] = {"sources": {}}
    sources = []
    if refresh_all or _all_due(session, y):
        sources.append(("yc_all", y["all_url"]))
    else:
        out["sources"]["yc_all"] = "not due"
    found: list[registry.Found] = []
    for name, url in sources:
        got = fetchcache.fetch(session, cfg, http, source=name, key=day, url=url)
        out["sources"][name] = got.status
        if got.status != "ok" or got.raw is None:
            continue
        kept, why = parse(got.raw, settings)
        got.row.item_count = len(kept)
        out["sources"][name] = f"ok: {len(kept)} kept, skipped {why}"
        found += kept
    if not found:
        out.update(added=[], known=0)
        return out
    res = registry.add(session, cfg, found)
    out.update(added=res["added"], known=len(res["known"]), skipped=res["skipped"])
    return out


def _all_due(session: Session, y: dict[str, Any]) -> bool:
    from ia.core.models import utcnow
    from ia.outreach.queue import as_utc

    prev = fetchcache.last_ok(session, "yc_all")
    days = float(y.get("all_refresh_days", 7))
    return prev is None or (utcnow() - as_utc(prev.fetched_at)).total_seconds() > days * 86400
