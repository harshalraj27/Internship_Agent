"""Domain fit (owner, 2026-12-10): what kind of product a company builds, classified by the free
API from PUBLIC company text only, into the domains of config/scoring.yaml
(speculative.domain_fit). Used by the `ia daily` skill gate; it does not change the score.

Text sent  company name, YC one-liner/description, and the company's own stored pages. YC pages
           are left out (they carry founder bios). Email addresses, phone numbers and the names
           of contacts/founders we know are removed first: contacts never go to a free API.
Cache      the AI cache key includes the exact text, so a company is classified again only when
           its stored text (or the domain list) changes. Nothing else is stored.
Budget     at most domain_fit.max_per_run requests per run, stopping as soon as every provider
           is cooling down or over its daily cap. The rest wait for the next run.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.ai import cache, quota
from ia.core.ai.base import get_spec
from ia.core.ai.router import run_task
from ia.core.ai.schemas import CompanyDomainInput, CompanyDomainOutput
from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.models import Company, CompanyPage, CompanyTarget, Contact, DiscoveredCompany
from ia.discovery import contacts_auto, rank

PAGE_CHARS = 1500
TOTAL_CHARS = 4000
_PHONE = re.compile(r"\+?\d[\d\s().-]{7,}\d")


def redact(text: str, names: list[str]) -> str:
    """Remove addresses, phone numbers and known people's names."""
    text = re.sub(r"(?m)^Email links:.*$", "", text)
    text = contacts_auto._ADDR.sub("[email]", text)
    text = _PHONE.sub("[number]", text)
    # Full names and each part of them ("Sanket led engineering at ..."): capitalised words only,
    # so a first name like "Will" doesn't blank the ordinary word.
    for n in sorted(names, key=len, reverse=True):
        text = re.sub(re.escape(n), "[name]", text, flags=re.I)
    for part in {p for n in names for p in n.split() if len(p) > 2}:
        text = re.sub(rf"\b{re.escape(part)}\b", "[name]", text)
    return text


def build_input(session: Session, company: Company, spec: dict[str, Any],
                ) -> CompanyDomainInput | None:  # fmt: skip
    """The exact text to classify, or None when we have no public text worth sending."""
    names = [n for n in session.scalars(select(Contact.name).where(
        Contact.company_id == company.id)) if n and "(" not in n and "@" not in n
        and n.lower() != company.name.lower()]  # fmt: skip
    parts: list[str] = []
    desc = rank.description_text(session, company.id)
    meta = session.get(DiscoveredCompany, company.id)
    if desc and (meta is None or meta.source not in ("hn", "x")):  # their text is a post
        parts.append(desc)
    for url, text in session.execute(select(CompanyPage.url, CompanyPage.text).where(
            CompanyPage.company_id == company.id, CompanyPage.status != "rejected")
            .order_by(CompanyPage.url)):  # fmt: skip
        if "ycombinator.com/" in url:
            names += [n for n, _ in contacts_auto.founders(text)]
        else:
            parts.append(redact(text or "", names)[:PAGE_CHARS])
    text = redact("\n\n".join(parts), names).strip()[:TOTAL_CHARS]
    if len(text) < 40:
        return None
    return CompanyDomainInput(company=company.name, text=text, domains=spec.get("domains", {}))


def lookup(session: Session, company: Company, spec: dict[str, Any]) -> CompanyDomainOutput | None:
    """The cached classification of the company's current text, if there is one."""
    inp = build_input(session, company, spec)
    if inp is None:
        return None
    hit = cache.get(session, get_spec("company_domain"), inp, allow_provisional=False)
    return hit.output if hit else None  # type: ignore[return-value]


def signal(session: Session, company: Company, spec: dict[str, Any]) -> dict[str, Any] | None:
    """What targets.compute stores as `_domain`."""
    out = lookup(session, company, spec) if spec.get("domains") else None
    if out is None:
        return None
    return {"value": out.domain, "target": out.domain in spec.get("target_domains", []),
            "quote": out.quote}  # fmt: skip


def due(session: Session, spec: dict[str, Any]) -> list[str]:
    """Companies without a classification, the ones it can change first: an email we could
    send, then exactly one matched skill (the gate case), then the raw score."""
    sendable = set(session.scalars(select(Contact.company_id).where(
        Contact.status == "active", Contact.email.is_not(None))))  # fmt: skip
    hidden = set(session.scalars(select(DiscoveredCompany.company_id).where(
        DiscoveredCompany.hidden.is_(True))))  # fmt: skip
    rows = []
    for t, c in session.execute(select(CompanyTarget, Company).join(
            Company, Company.id == CompanyTarget.company_id).where(
            CompanyTarget.flag == "speculative", Company.removed_at.is_(None))):  # fmt: skip
        if c.id in hidden or lookup(session, c, spec) is not None:
            continue
        sig = json.loads(t.signals_json or "{}")
        n = len(sig.get("skill_overlap", {}).get("matched", []))
        raw = sig.get("_raw_score", {}).get("value")
        rows.append((c.id not in sendable, n != 1, -(raw if raw is not None else -1e9), c.id))
    return [r[-1] for r in sorted(rows)]


def classify_due(cfg: Config, spec: dict[str, Any], *, limit: int | None = None,
                 client: httpx.Client | None = None) -> dict[str, Any]:  # fmt: skip
    out: dict[str, Any] = {"classified": 0, "failed": 0, "left": 0, "stopped": None}
    if not spec.get("domains"):
        return out
    with session_scope(cfg) as s:
        ids = due(s, spec)
    limit = int(spec.get("max_per_run", 60)) if limit is None else limit
    tried = 0
    for cid in ids:
        if tried >= limit:
            out["stopped"] = f"max {limit} per run"
            break
        with session_scope(cfg) as s:  # one transaction per company: the DB isn't held
            if not quota.available(s, cfg):
                out["stopped"] = f"no free-API budget: {quota.blocked(s, cfg)}"
                break
            c = s.get(Company, cid)
            inp = build_input(s, c, spec) if c else None
            if inp is None:
                continue
            tried += 1
            res = run_task(s, cfg, "company_domain", inp, client=client)
            out["classified" if res.output is not None else "failed"] += 1
    out["left"] = len(ids) - tried
    return out
