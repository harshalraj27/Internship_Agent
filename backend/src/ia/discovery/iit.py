"""Founders who studied at an IIT, read from public company pages we already stored (decision 039).

Only two places count, because other text names employees, mentors or customers:
  - a YC page, after its "Active Founders" heading;
  - any other page, when a founder title stands shortly before the IIT.
The quote and its page are kept so the owner can check the match. LinkedIn is never read, and the
owner's own alumni tick (CompanyState.alumni) is separate and never written here.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ia.core.models import CompanyPage

ROORKEE = "IIT Roorkee"
_IIT = re.compile(
    r"(?:\bIITs?\b|\bIndian Institutes? of Technology\b)(?!\W*(?:\w+\W+)?Research Park)"
    r"(?P<r>[\s,-]*\(?Roorkee)?|(?P<iitr>\bIITR\b)")
_FOUNDER = re.compile(
    r"\bco-?founders?\b(?!['’])|\bfounder\s*(?:&|and|/|,)\s*(?:c[eto]o\b|chief)|\bfounded by\b",
    re.I)
_BEFORE, _AFTER = 200, 40


def find(url: str, text: str) -> dict[str, Any] | None:
    """{"value": "IIT Roorkee" | "IIT", "quote", "url"}; Roorkee wins over another IIT."""
    start = 0
    yc = "ycombinator.com/companies/" in url
    if yc:
        start = text.find("Active Founders")
        if start < 0:
            return None
    best = None
    for m in _IIT.finditer(text, start):
        quote = text[max(start, m.start() - _BEFORE):m.end() + _AFTER]
        if not yc and not _FOUNDER.search(quote[: m.start() - max(start, m.start() - _BEFORE)]):
            continue
        roorkee = bool(m["r"] or m["iitr"])
        if roorkee or best is None:
            best = {"value": ROORKEE if roorkee else "IIT", "url": url,
                    "quote": re.sub(r"\s+", " ", quote).strip()}  # fmt: skip
        if roorkee:
            break
    return best


def by_company(session: Session) -> dict[str, dict[str, Any]]:
    """Every company with such a founder, in one query."""
    out: dict[str, dict[str, Any]] = {}
    for cid, url, text in session.execute(
            select(CompanyPage.company_id, CompanyPage.url, CompanyPage.text).where(
                CompanyPage.status != "rejected",
                or_(CompanyPage.text.contains("IIT"),
                    CompanyPage.text.contains("Institute of Technology"),
                    CompanyPage.text.contains("Institutes of Technology")))
            .order_by(CompanyPage.id)):  # fmt: skip
        if out.get(cid, {}).get("value") != ROORKEE and (hit := find(url, text or "")):
            if cid not in out or hit["value"] == ROORKEE:
                out[cid] = hit
    return out
