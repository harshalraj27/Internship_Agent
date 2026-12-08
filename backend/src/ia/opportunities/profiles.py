"""Company size (employees) and funding stage, for the speculative size/stage adjustment.

Values come from two places:
  owner      `size:` / `stage:` in companies.yaml. Approved by definition; they win.
  proposal   Claude Code proposes values (`ia company profile-propose`). Each value needs a
             public URL and an exact quote. The quote is checked against the fetched page,
             the employee number must appear in its quote, and the stage keyword in its quote.
             Accepted automatically once the quotes check out (decision 014); the owner
             can reject a value or edit it (`owner_edit`, no quote needed).
Adjustment (config/scoring.yaml `speculative.size_stage`): additive points on the hiring-signal
score. Startup (employees in range and/or stage seed..series C) gets the bonus. More than
`large_employees_over` employees gets the penalty. No data or anything else: 0.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.models import Company, CompanyProfile, utcnow
from ia.opportunities import web

STAGES = ("pre_seed", "seed", "series_a", "series_b", "series_c", "series_d_plus", "public",
          "acquired", "private")  # fmt: skip

# What the stage quote must say. A quote that names a later round doesn't make an earlier one.
_STAGE_EVIDENCE = {
    "pre_seed": r"pre-?seed",
    "seed": r"\bseed\b",
    "series_a": r"\bseries\s+a\b",
    "series_b": r"\bseries\s+b\b",
    "series_c": r"\bseries\s+c\b",
    "series_d_plus": r"\bseries\s+[d-k]\b",
    "public": r"\b(nasdaq|nyse|nse|bse|ipo|initial public offering|traded as|publicly traded|"
    r"publicly listed|listed on)\b",
    "acquired": r"\b(acquired|acquisition|subsidiary|parent)\b",
    "private": r"\b(private(ly held)?|bootstrapped)\b",
}


class ProfileError(Exception):
    pass


def _squash(s: str) -> str:
    s = s.replace("â€™", "'").replace("â€“", "-").replace("â€”", "-")
    return re.sub(r"\s+", " ", s).strip()


def numbers_in(text: str) -> list[int]:
    return [int(n.replace(",", "")) for n in re.findall(r"\d{1,3}(?:,\d{3})+|\d+", text)]


def normalize_stage(text: str) -> str | None:
    """Free text (owner YAML) -> one of STAGES, or None if unclear."""
    t = text.lower().strip().replace("-", " ").replace("_", " ")
    if t in ("pre seed", "preseed"):
        return "pre_seed"
    m = re.search(r"series\s+([a-k])\b", t)
    if m:
        return {"a": "series_a", "b": "series_b", "c": "series_c"}.get(m.group(1), "series_d_plus")
    words = (
        ("seed", r"\bseed\b"),
        ("public", r"public|ipo|listed"),
        ("acquired", r"acquired|subsidiary"),
        ("private", r"private|bootstrap"),
    )
    for key, pat in words:
        if re.search(pat, t):
            return key
    return None


def _check_quote(url: str, quote: str, http: httpx.Client) -> str:
    """Fetch the page, return the quote as it appears there (whitespace-squashed)."""
    page = web.fetch_page(url, http)
    if page.status != 200 or page.error:
        raise ProfileError(f"{url}: HTTP {page.status or page.error}")
    q = _squash(quote)
    if q not in _squash(page.text):
        raise ProfileError(f"quote not found verbatim on {url}: {quote!r}")
    return q


def propose(
    session: Session,
    http: httpx.Client,
    company_id: str,
    *,
    employees: int | None = None,
    employees_url: str | None = None,
    employees_quote: str | None = None,
    stage: str | None = None,
    stage_url: str | None = None,
    stage_quote: str | None = None,
) -> CompanyProfile:
    if session.get(Company, company_id) is None:
        raise ProfileError(f"no company {company_id}")
    if employees is None and stage is None:
        raise ProfileError("propose employees and/or stage")
    if employees is not None:
        if not (employees_url and employees_quote):
            raise ProfileError("employees needs --employees-url and --employees-quote")
        employees_quote = _check_quote(employees_url, employees_quote, http)
        if employees not in numbers_in(employees_quote):
            raise ProfileError(f"{employees} does not appear in the quote {employees_quote!r}")
    if stage is not None:
        if stage not in STAGES:
            raise ProfileError(f"stage must be one of {STAGES}")
        if not (stage_url and stage_quote):
            raise ProfileError("stage needs --stage-url and --stage-quote")
        stage_quote = _check_quote(stage_url, stage_quote, http)
        if not re.search(_STAGE_EVIDENCE[stage], stage_quote, re.I):
            raise ProfileError(f"the quote does not say {stage}: {stage_quote!r}")
    row = session.get(CompanyProfile, company_id) or CompanyProfile(company_id=company_id)
    row.employees, row.employees_url, row.employees_quote = (
        employees,
        employees_url,
        employees_quote,
    )
    row.stage, row.stage_url, row.stage_quote = stage, stage_url, stage_quote
    row.status, row.proposed_at, row.decided_at = "approved", utcnow(), utcnow()
    session.add(row)
    audit.record(session, actor="system", action="profile_auto_accept", entity_type="company",
                 entity_id=company_id, after="approved",
                 details={"employees": employees, "stage": stage})  # fmt: skip
    return row


def decide(session: Session, company_id: str | None, status: str) -> list[str]:
    """Owner: approve or reject one company's values, or every proposed one (company_id
    None). Rejecting removes the values from the score; they stay stored for the record."""
    if status not in ("approved", "rejected"):
        raise ProfileError("status must be approved or rejected")
    if company_id:
        q = select(CompanyProfile).where(CompanyProfile.company_id == company_id)
    else:
        q = select(CompanyProfile).where(CompanyProfile.status == "proposed")
    rows = session.scalars(q).all()
    if not rows:
        raise ProfileError(f"no profile for {company_id or 'any company'}")
    for r in rows:
        before, r.status, r.decided_at = r.status, status, utcnow()
        audit.record(session, actor="owner", action=f"profile_{status}", entity_type="company",
                     entity_id=r.company_id, before=before, after=status)  # fmt: skip
    return [r.company_id for r in rows]


def owner_edit(
    session: Session, company_id: str, *, employees: int | None, stage: str | None
) -> CompanyProfile:
    """Owner sets size/stage directly (no quote: the owner is the source)."""
    if session.get(Company, company_id) is None:
        raise ProfileError(f"no company {company_id}")
    if stage is not None and stage not in STAGES:
        raise ProfileError(f"stage must be one of {STAGES}")
    if employees is not None and employees < 1:
        raise ProfileError("employees must be positive")
    row = session.get(CompanyProfile, company_id) or CompanyProfile(company_id=company_id)
    before = row.status
    row.employees, row.stage = employees, stage
    row.employees_url = row.employees_quote = row.stage_url = row.stage_quote = None
    row.status, row.decided_at = "owner_edit", utcnow()
    session.add(row)
    audit.record(session, actor="owner", action="profile_edit", entity_type="company",
                 entity_id=company_id, before=before, after="owner_edit",
                 details={"employees": employees, "stage": stage})  # fmt: skip
    return row


@dataclass
class SizeStage:
    employees: int | None
    stage: str | None
    source: str  # owner | quoted page


def effective(session: Session, c: Company) -> SizeStage | None:
    entry = json.loads(c.entry_json)
    size, stage = entry.get("size"), entry.get("stage")
    if size or stage:
        nums = numbers_in(str(size or ""))
        return SizeStage(nums[0] if nums else None,
                         normalize_stage(str(stage)) if stage else None, "owner")  # fmt: skip
    row = session.get(CompanyProfile, c.id)
    if row and row.status == "approved":
        return SizeStage(row.employees, row.stage, "quoted page")
    if row and row.status == "owner_edit":
        return SizeStage(row.employees, row.stage, "owner")
    return None


def adjustment(ss: SizeStage | None, cfg: dict[str, Any]) -> tuple[float, str] | None:
    """(points, note) from config `speculative.size_stage`, or None without data."""
    if ss is None or (ss.employees is None and ss.stage is None):
        return None
    lo, hi = cfg.get("startup_employees", [20, 500])
    facts = ", ".join(x for x in (f"{ss.employees:,} employees" if ss.employees else "",
                                   f"stage {ss.stage}" if ss.stage else "") if x)  # fmt: skip
    if ss.employees is not None and ss.employees > cfg.get("large_employees_over", 5000):
        return float(cfg.get("large_points", -4)), f"large company ({facts}; {ss.source})"
    size_ok = ss.employees is None or lo <= ss.employees <= hi
    stage_ok = ss.stage is None or ss.stage in cfg.get("startup_stages", [])
    if size_ok and stage_ok:
        return float(cfg.get("startup_points", 8)), f"startup ({facts}; {ss.source})"
    return 0.0, f"neither startup nor large ({facts}; {ss.source})"
