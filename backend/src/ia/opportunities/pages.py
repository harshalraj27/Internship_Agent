"""company_pages: public company pages, fetch-checked, stored verbatim for exact quoting.

A page gets in two ways:
  - the owner lists it under `public_pages` in companies.yaml -> stored as `approved`;
  - Claude Code proposes it (`ia company pages-propose`). The fetch check must pass, then the
    page is accepted automatically (decision 014): `approved` unless the generic-page rule
    says it is a careers/marketing/legal page or has too little text, which makes it `generic`.
The owner can hide a page at any time (`rejected`), or approve a `generic` one.
Check = HTTP 200, HTML, and the company name appears in the page text or title.
Only `approved` pages feed signals and may be quoted in speculative emails.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.hashing import normalize_text, sha256_hex
from ia.core.models import Company, CompanyPage, utcnow
from ia.opportunities import web
from ia.opportunities.companies import CompanyEntry

STATUSES = ("proposed", "approved", "generic", "rejected")
MIN_WORDS = 120  # fewer words than this: a JS shell or a teaser, nothing worth quoting
# Last URL path segment of pages that only list jobs, sell, or are legal boilerplate.
_GENERIC_SEGMENTS = {
    "careers", "career", "jobs", "job", "join", "join-us", "joinus", "work-with-us",
    "open-positions", "openings", "vacancies", "life", "culture", "benefits", "pricing",
    "plans", "contact", "contact-us", "demo", "request-demo", "signup", "sign-up", "login",
    "privacy", "privacy-policy", "terms", "terms-of-service", "legal", "cookies", "customers",
}  # fmt: skip
# Sub-domains whose root is a blog, not a home page (blog.cloudflare.com, tech.phonepe.com).
_CONTENT_HOSTS = {"blog", "blogs", "tech", "engineering", "eng", "developer", "developers",
                  "research", "news", "newsroom", "press"}  # fmt: skip


class PageError(Exception):
    pass


def generic_reason(url: str, text: str) -> str | None:
    """Why a fetched page is not worth quoting, or None. Deterministic, no AI."""
    parts = urlparse(url)
    path = parts.path.strip("/").lower()
    seg = path.rsplit("/", 1)[-1] if path else ""
    seg = re.sub(r"\.(html?|php|aspx?)$", "", seg)
    content_host = (parts.hostname or "").split(".")[0] in _CONTENT_HOSTS
    if not content_host and (not path or re.fullmatch(r"[a-z]{2}(-[a-z]{2})?", path)):
        return "home page (marketing)"
    if seg in _GENERIC_SEGMENTS or path.startswith(("careers", "jobs")):
        return f"generic page ({seg or path})"
    words = len(text.split())
    if words < MIN_WORDS:
        return f"too little text ({words} words < {MIN_WORDS})"
    return None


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


def _auto_status(url: str, text: str) -> tuple[str, str | None]:
    why = generic_reason(url, text)
    return ("generic", why) if why else ("approved", None)


def propose(
    session: Session, company_id: str, url: str, kind: str, http: httpx.Client
) -> CompanyPage:
    """Fetch-check and store a page. Accepted automatically unless the generic rule says no;
    an owner decision already on the page (approved/rejected by the owner) is kept."""
    c = session.get(Company, company_id)
    if c is None:
        raise PageError(f"unknown company {company_id!r}")
    page, why = check(c.name, url, http)
    if why:
        raise PageError(f"{url}: {why}; not stored")
    existing = session.scalar(
        select(CompanyPage).where(CompanyPage.company_id == company_id, CompanyPage.url == url)
    )
    status, reason = _auto_status(url, normalize_text(page.text))
    if existing is not None and existing.status == "rejected":
        status, reason = "rejected", "hidden by owner earlier"
    row = _store(session, company_id, url, kind, page, status)
    audit.record(session, actor="system", action="page_auto_review", entity_type="company",
                 entity_id=company_id, after=status,
                 details={"url": url, "reason": reason})  # fmt: skip
    return row


def auto_review(session: Session) -> dict[str, list[str]]:
    """Apply the auto-accept rule to pages still `proposed` (stored before decision 014)."""
    out: dict[str, list[str]] = {"approved": [], "generic": []}
    for r in session.scalars(select(CompanyPage).where(CompanyPage.status == "proposed")):
        status, reason = _auto_status(r.url, r.text)
        r.status = status
        out[status].append(f"{r.company_id} {r.url}" + (f" ({reason})" if reason else ""))
        audit.record(session, actor="system", action="page_auto_review", entity_type="company",
                     entity_id=r.company_id, before="proposed", after=status,
                     details={"url": r.url, "reason": reason})  # fmt: skip
    return out


def decide(session: Session, company_id: str, url: str | None, status: str) -> list[str]:
    """Owner: approve or hide (reject) pages: one URL, or all non-rejected ones when url is
    None and status is rejected, or all generic/proposed ones when approving."""
    if status not in ("approved", "rejected"):
        raise PageError("status must be approved or rejected")
    q = select(CompanyPage).where(CompanyPage.company_id == company_id)
    if url:
        q = q.where(CompanyPage.url == url)
    elif status == "approved":
        q = q.where(CompanyPage.status.in_(("proposed", "generic")))
    else:
        q = q.where(CompanyPage.status != "rejected")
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
    """Owner-listed public_pages are approved by definition; fetch only ones not stored yet.
    Everything is fetched first and then stored, so no request waits with the write lock."""
    out: dict[str, list[str]] = {"stored": [], "failed": []}
    got = []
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
            got.append((e, pp, page))
    for e, pp, page in got:
        _store(session, e.id, pp.url, pp.kind, page, "approved")
        out["stored"].append(f"{e.id} {pp.url}")
    return out
