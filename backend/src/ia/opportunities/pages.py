"""company_pages: public company pages, fetch-checked, stored verbatim for exact quoting.

A page gets in two ways:
  - the owner lists it under `public_pages` in companies.yaml -> stored as `approved`;
  - Claude Code proposes it (`ia company pages-propose`) -> stored as `proposed` only if the
    fetch check passes; the owner approves or rejects it.
Check = HTTP 200, HTML, and the company name appears in the page text or title.
Only `approved` pages feed signals now and quotes in Phase 3.
"""

from __future__ import annotations

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.hashing import normalize_text, sha256_hex
from ia.core.models import Company, CompanyPage, utcnow
from ia.opportunities import web
from ia.opportunities.companies import CompanyEntry


class PageError(Exception):
    pass


def check(name: str, url: str, http: httpx.Client) -> tuple[web.Page, str | None]:
    """(page, None) if it passes, else (page, why not)."""
    page = web.fetch_page(url, http)
    if page.status != 200:
        return page, f"HTTP {page.status or page.error}"
    if page.error:
        return page, page.error
    hay = (page.text + " " + (page.title or "")).lower()
    if name.lower() not in hay:
        return page, f"company name {name!r} not on the page"
    return page, None


def _store(session: Session, company_id: str, url: str, kind: str, page: web.Page,
           status: str) -> CompanyPage:  # fmt: skip
    text = normalize_text(page.text)
    row = session.scalar(
        select(CompanyPage).where(CompanyPage.company_id == company_id, CompanyPage.url == url)
    )
    if row is None:
        row = CompanyPage(company_id=company_id, url=url)
        session.add(row)
    row.kind, row.status, row.http_status = kind, status, page.status
    row.title, row.text, row.content_hash = page.title, text, sha256_hex(text)
    row.fetched_at = utcnow()
    session.flush()
    return row


def propose(
    session: Session, company_id: str, url: str, kind: str, http: httpx.Client
) -> CompanyPage:
    c = session.get(Company, company_id)
    if c is None:
        raise PageError(f"unknown company {company_id!r}")
    page, why = check(c.name, url, http)
    if why:
        raise PageError(f"{url}: {why}; not proposed")
    existing = session.scalar(
        select(CompanyPage).where(CompanyPage.company_id == company_id, CompanyPage.url == url)
    )
    status = existing.status if existing and existing.status != "proposed" else "proposed"
    row = _store(session, company_id, url, kind, page, status)
    audit.record(session, actor="system", action="page_propose", entity_type="company",
                 entity_id=company_id, after=status, details={"url": url})  # fmt: skip
    return row


def decide(session: Session, company_id: str, url: str | None, status: str) -> list[str]:
    """Owner: approve or reject proposed pages (one URL, or all proposed ones)."""
    q = select(CompanyPage).where(CompanyPage.company_id == company_id)
    q = q.where(CompanyPage.url == url) if url else q.where(CompanyPage.status == "proposed")
    rows = session.scalars(q).all()
    if not rows:
        raise PageError("no matching pages")
    for r in rows:
        before, r.status = r.status, status
        audit.record(session, actor="owner", action=f"page_{status}", entity_type="company",
                     entity_id=company_id, before=before, after=status,
                     details={"url": r.url})  # fmt: skip
    return [r.url for r in rows]


def sync_yaml_pages(session: Session, entries: list[CompanyEntry], http: httpx.Client) -> dict:
    """Owner-listed public_pages are approved by definition; fetch only ones not stored yet."""
    out: dict[str, list[str]] = {"stored": [], "failed": []}
    for e in entries:
        for pp in e.public_pages:
            have = session.scalar(
                select(CompanyPage).where(CompanyPage.company_id == e.id, CompanyPage.url == pp.url)
            )
            if have is not None and have.status == "approved":
                continue
            page, why = check(e.name, pp.url, http)
            if why:
                out["failed"].append(f"{e.id} {pp.url}: {why}")
                continue
            _store(session, e.id, pp.url, pp.kind, page, "approved")
            out["stored"].append(f"{e.id} {pp.url}")
    return out
