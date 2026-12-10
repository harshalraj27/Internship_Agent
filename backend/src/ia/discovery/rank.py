"""Ranking points for discovered companies (rules; config/scoring.yaml speculative.discovery).

Added to the hiring-signal score the same way as the size/stage points: they move the score,
missing data adds 0, and the breakdown keeps one line per point so the owner can see why.
  location   INDIA / REMOTE_FRIENDLY / ABROAD_ONSITE (ABROAD is ranked lower, never dropped)
  yc_batch   a recent YC batch
  intern     "intern"/"internship" in its HN post or any stored page of it
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.models import CompanyPage, DiscoveredCompany, HnPost

INTERN = re.compile(r"\b(intern|interns|internship|internships)\b", re.I)
ELIGIBILITY_REASON = {
    "INDIA": "India location: no posting yet, so not decided by rule",
    "REMOTE_FRIENDLY": "remote-friendly; hiring from India not confirmed",
    "ABROAD_ONSITE": "onsite abroad: work authorization unknown",
}


def batch_year(batch: str | None) -> int | None:
    m = re.search(r"(19|20)\d{2}", batch or "")
    return int(m.group(0)) if m else None


def intern_mentioned(session: Session, company_id: str) -> str | None:
    if session.scalar(select(HnPost.id).where(HnPost.company_id == company_id,
                                              HnPost.intern.is_(True))):  # fmt: skip
        return "HN post mentions interns"
    for url, text in session.execute(select(CompanyPage.url, CompanyPage.text).where(
            CompanyPage.company_id == company_id, CompanyPage.status != "rejected")):  # fmt: skip
        if INTERN.search(text or ""):
            return f"'intern' on {url}"
    return None


def points(session: Session, meta: DiscoveredCompany, cfg: dict[str, Any],
           year: int) -> list[dict[str, Any]]:  # fmt: skip
    out: list[dict[str, Any]] = []
    loc = cfg.get("location_points", {})
    if meta.location_bucket in loc:
        out.append({"name": "location", "value": float(loc[meta.location_bucket]),
                    "note": meta.location_bucket})  # fmt: skip
    y = batch_year(meta.yc_batch)
    if y is not None and y >= year - int(cfg.get("yc_batch_recent_years", 2)):
        out.append({"name": "yc_batch", "value": float(cfg.get("yc_batch_points", 4)),
                    "note": f"YC {meta.yc_batch}"})  # fmt: skip
    why = intern_mentioned(session, meta.company_id)
    if why:
        out.append({"name": "intern", "value": float(cfg.get("intern_mention_points", 6)),
                    "note": why})  # fmt: skip
    if meta.is_hiring and cfg.get("hiring_points"):
        out.append({"name": "hiring", "value": float(cfg["hiring_points"]),
                    "note": "says it is hiring"})  # fmt: skip
    return out


def description_text(session: Session, company_id: str) -> str | None:
    """yc-oss one-liner + description, for skill overlap (public text, local rules only)."""
    m = session.get(DiscoveredCompany, company_id)
    if m is None:
        return None
    return "\n".join(x for x in (m.one_liner, m.description) if x) or None
