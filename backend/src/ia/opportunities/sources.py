"""The monitoring registry: every place we look for jobs, and whether looking works.

Nothing new is stored. A board is a company with an `ats` entry; its health comes from its
`board_fetches`. A portal we may not read is noted in `discovered_companies.probe_json`.

  monitored      last check worked
  unavailable    the last checks failed; retried after 1, 2, 4 ... 16 days
  auth_required  the board answers 401/403
  manual         the site has a bot check or forbids crawling: the owner opens it
  unsupported    a platform this tool cannot read
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.models import BoardFetch, Company, DiscoveredCompany, utcnow
from ia.outreach.queue import as_utc

OK = ("ok", "partial")
MAX_REST_DAYS = 16

# Portal of a job URL. Bot checks and robots rules were seen on 2026-12-23 (decision 032).
PORTALS: list[tuple[str, str]] = [
    ("greenhouse", r"greenhouse\.io$"), ("lever", r"lever\.co$"), ("ashby", r"ashbyhq\.com$"),
    ("oracle", r"oraclecloud\.com$"), ("amazon", r"amazon\.jobs$"),
    ("keka", r"keka\.com$"),
    ("workday", r"(myworkdayjobs|myworkdaysite)\.com$"),
    ("smartrecruiters", r"smartrecruiters\.com$"), ("icims", r"icims\.com$"),
    ("successfactors", r"(successfactors\.(com|eu)|jobs\.sap\.com)$"),
    ("workable", r"workable\.com$"), ("linkedin", r"linkedin\.com$"),
    ("wellfound", r"wellfound\.com$"), ("internshala", r"internshala\.com$"),
    ("unstop", r"unstop\.com$"),
]  # fmt: skip
MANUAL = {
    "workday": "Workday shows a bot check to automated readers",
    "linkedin": "LinkedIn does not allow automated access",
    "wellfound": "read only through its alert emails; open it yourself",
    "internshala": "read only through its alert emails; open it yourself",
    "unstop": "read only through its alert emails; open it yourself",
}


def portal_kind(url: str | None) -> str:
    host = urlsplit(url or "").netloc.lower().split(":")[0]
    return next((k for k, p in PORTALS if re.search(rf"(^|\.){p}", host)), "other")


@dataclass
class Source:
    company_id: str
    company_name: str
    kind: str
    token: str
    state: str
    detail: str
    jobs: int
    last_checked: datetime | None
    last_ok: datetime | None
    next_check: datetime | None


def _failures(rows: list[BoardFetch]) -> int:
    """Failed checks since the last good one; `rows` newest first."""
    n = 0
    for r in rows:
        if r.status in OK:
            break
        n += 1
    return n


def _next(rows: list[BoardFetch]) -> datetime | None:
    """When a failing board is tried again. The first failure is retried on the next run."""
    n = _failures(rows)
    if n < 2:
        return None
    return as_utc(rows[0].fetched_at) + timedelta(days=min(2 ** (n - 2), MAX_REST_DAYS))


def due(session: Session, company_id: str, now: datetime | None = None) -> bool:
    rows = session.scalars(select(BoardFetch).where(BoardFetch.company_id == company_id)
                           .order_by(BoardFetch.id.desc()).limit(8)).all()  # fmt: skip
    at = _next(list(rows)) if rows else None
    # An hour of slack: the daily run does not start at the same second each day.
    return at is None or at - timedelta(hours=1) <= (now or utcnow())


def overview(session: Session) -> list[Source]:
    fetches: dict[str, list[BoardFetch]] = {}
    for r in session.scalars(select(BoardFetch).where(
            BoardFetch.fetched_at >= utcnow() - timedelta(days=60)).order_by(
            BoardFetch.id.desc())):  # fmt: skip
        fetches.setdefault(r.company_id, []).append(r)
    out = []
    for c in session.scalars(select(Company).where(
            Company.removed_at.is_(None), Company.mode == "auto",
            Company.ats_kind.is_not(None)).order_by(Company.name)):  # fmt: skip
        rows = fetches.get(c.id, [])
        last = rows[0] if rows else None
        good = next((r for r in rows if r.status in OK), None)
        if last is None:
            state, detail = "monitored", "not checked yet"
        elif last.status in OK:
            state, detail = "monitored", last.error or ""
        elif last.http_status in (401, 403):
            state, detail = "auth_required", last.error or ""
        else:
            state, detail = "unavailable", f"{last.error}, {_failures(rows)} in a row"
        out.append(Source(c.id, c.name, c.ats_kind or "", c.ats_token or "", state, detail,
                          good.job_count if good else 0, last.fetched_at if last else None,
                          good.fetched_at if good else None, _next(rows)))  # fmt: skip
    for m, c in session.execute(select(DiscoveredCompany, Company).join(
            Company, Company.id == DiscoveredCompany.company_id).where(
            Company.removed_at.is_(None), DiscoveredCompany.probe_json.like('%"portal"%'),
            Company.ats_kind.is_(None))).all():  # fmt: skip
        p = json.loads(m.probe_json or "{}")["portal"]
        out.append(Source(c.id, c.name, p["kind"], p["host"], p["state"], p["detail"], 0,
                          m.last_seen_at, None, None))  # fmt: skip
    return out
