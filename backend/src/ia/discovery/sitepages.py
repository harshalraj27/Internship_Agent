"""Public pages of discovered companies: the YC page (approved, quotable), the website home
page, and up to five same-site careers/contact/about pages found in its links (stored under
the decision-014 rule, so home/careers/contact pages are `generic`: kept for contact
proposals and signals, never quoted in emails).

mailto: links are not visible text, so their addresses are appended to the stored text as one
line "Email links: a@x.com b@x.com". The verbatim rule for contacts then holds against the
stored text itself.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.hashing import normalize_text
from ia.core.models import Company, CompanyPage
from ia.opportunities import pages, web

_PAGE_WORDS = re.compile(r"career|jobs|join|hiring|contact|about|team|company", re.I)
MAX_EXTRA = 5


def mailtos(links: list[str]) -> list[str]:
    out: list[str] = []
    for h in links:
        if h.lower().startswith("mailto:"):
            addr = unquote(h[7:].split("?", 1)[0]).strip()
            if "@" in addr and addr.lower() not in [o.lower() for o in out]:
                out.append(addr)
    return out


def with_mailtos(page: web.Page) -> web.Page:
    found = [a for a in mailtos(page.links) if a.lower() not in page.text.lower()]
    if not found:
        return page
    page.text = page.text + "\n\nEmail links: " + " ".join(found)
    return page


def same_site_links(base: str, links: list[str]) -> list[str]:
    host = (urlparse(base).hostname or "").removeprefix("www.")
    out: list[str] = []
    for h in links:
        if h.startswith(("mailto:", "tel:", "#", "javascript:")):
            continue
        u = urljoin(base, h).split("#", 1)[0]
        p = urlparse(u)
        if p.scheme != "https" or (p.hostname or "").removeprefix("www.") != host:
            continue
        if _PAGE_WORDS.search(p.path) and u.rstrip("/") != base.rstrip("/") and u not in out:
            out.append(u)
    return sorted(out, key=_link_rank)[:MAX_EXTRA]


def _link_rank(url: str) -> int:
    """Pages most likely to show a person's or a hiring address first (sort is stable)."""
    path = urlparse(url).path.lower()
    for i, words in enumerate((r"contact", r"team|about", r"career|jobs|join|hiring")):
        if re.search(words, path):
            return i + 10 * (path.rstrip("/").count("/") > 1)  # /jobs/123 after every section
    return 20


def _store_page(session: Session, c: Company, url: str, kind: str, page: web.Page) -> CompanyPage:
    existing = session.scalar(
        select(CompanyPage).where(CompanyPage.company_id == c.id, CompanyPage.url == url)
    )
    status, reason = pages._auto_status(url, normalize_text(page.text))
    if existing is not None and existing.status == "rejected":
        status, reason = "rejected", "hidden by owner earlier"
    row = pages._store(session, c.id, url, kind, page, status)
    audit.record(session, actor="system", action="page_auto_review", entity_type="company",
                 entity_id=c.id, after=status,
                 details={"url": url, "reason": reason, "via": "discovery"})  # fmt: skip
    return row


def read_site(name: str, site: str | None, http: httpx.Client) -> dict[str, Any]:
    """Home page + same-site careers/contact pages, not stored yet (network only, so callers
    do not hold the write lock). Returns {"pages": [(url, kind, page)], "failed", "links"}."""
    out: dict[str, Any] = {"pages": [], "failed": [], "links": []}
    if not site:
        return out
    home = web.fetch_page(site, http)
    if not home.ok:
        out["failed"].append(f"{site}: HTTP {home.status or home.error}")
        return out
    out["links"] = home.links
    if name.lower() not in (home.text + " " + (home.title or "")).lower():
        out["failed"].append(f"{site}: company name not on the page")
        return out
    out["pages"].append((site, "product", with_mailtos(home)))
    for u in same_site_links(home.final_url or site, home.links):
        p = web.fetch_page(u, http)
        if not p.ok:
            out["failed"].append(f"{u}: HTTP {p.status or p.error}")
            continue
        kind = "careers" if re.search(r"career|jobs|join|hiring", u, re.I) else "product"
        out["pages"].append((u, kind, with_mailtos(p)))
        out["links"] += p.links
    return out


def store_site(session: Session, c: Company, read: dict[str, Any]) -> list[str]:
    """Store what read_site returned; the stored URLs."""
    for url, kind, page in read["pages"]:
        _store_page(session, c, url, kind, page)
    return [url for url, _, _ in read["pages"]]


def has_site_pages(session: Session, company_id: str, website: str | None) -> bool:
    if not website:
        return True
    return session.scalar(select(CompanyPage.id).where(
        CompanyPage.company_id == company_id, CompanyPage.url == website)) is not None  # fmt: skip
