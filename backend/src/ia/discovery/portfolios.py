"""Investor portfolio pages (config/discovery.yaml `extra_sources`): company names and websites.

Each source is one public list page whose links match `link` (a regex on the URL path). Every
linked company page is read once for the company's name (page title), website (the first outside
link that isn't the investor's own) and one-line description. Companies that have exited are
skipped. Found companies then go through the normal pages / probe / domain / contact steps.
A source is read again after `refresh_days`.
"""

from __future__ import annotations

import html
import re
import time
from collections import Counter
from datetime import timedelta
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import Company, DiscoveredCompany, DiscoveryFetch, utcnow
from ia.discovery import buckets, registry
from ia.discovery.contact_sources import host_of, never_fetch
from ia.opportunities import web

PAUSE_S = 0.3
_NOT_SITES = ("google.com", "goo.gl", "tinyurl.com", "substack.com", "apple.com", "spotify.com",
              "linktr.ee", "bit.ly", "github.com", "wikipedia.org", "notion.site")  # fmt: skip
_EXITED = re.compile(r"\bstatus\s*:?\s*(acquired|exited|closed|shut ?down|public|ipo)\b", re.I)
_REGION = re.compile(r"^regions?$\s*^(.+)$", re.I | re.M)
_META = re.compile(r"<meta[^>]+(?:name|property)=[\"'](?:og:)?description[\"'][^>]*>", re.I)


def detail_links(base: str, links: list[str], src: dict[str, Any]) -> list[str]:
    pat = re.compile(src["link"])
    skip = set(src.get("skip", []))
    out: list[str] = []
    for h in links:
        u = urljoin(base, h).split("#", 1)[0].split("?", 1)[0].rstrip("/")
        p = urlparse(u)
        if p.scheme == "https" and host_of(u) == host_of(base) and pat.fullmatch(p.path) \
                and p.path.rsplit("/", 1)[-1] not in skip and u not in out:  # fmt: skip
            out.append(u)
    return out


def _meta(markup: str) -> str:
    m = _META.search(markup)
    c = re.search(r'content="([^"]*)"|content=\'([^\']*)\'', m.group(0)) if m else None
    return html.unescape((c.group(1) or c.group(2) or "") if c else "").strip()


def parse_detail(url: str, markup: str, src: dict[str, Any], listed: set[str],
                 ) -> dict[str, Any] | None:  # fmt: skip
    """{name, website, one_liner, bucket, exited} of one company page, or None."""
    text, title, links = web._parse(markup, " ", " ")
    drop = [x.lower() for x in src.get("title_drop", [])]
    parts = [p.strip() for p in re.split(r"\s[|–—-]\s", title or "")]
    name = next((p for p in parts if p and not any(d in p.lower() for d in drop)), None)
    own = host_of(url)
    base = ".".join(own.split(".")[-2:])
    sites = [h for h in links if h.startswith("http") and host_of(h) not in listed
             and not host_of(h).endswith(base) and not never_fetch(h)
             and not any(host_of(h) == d or host_of(h).endswith("." + d) for d in _NOT_SITES)]
    if not name or not sites or len(name) > 60:
        return None
    slug = re.sub(r"[^a-z0-9]", "", url.rsplit("/", 1)[-1].lower())
    best = next((s for s in sites if slug[:6] and slug[:6] in host_of(s).replace("-", "")),
                sites[0])  # fmt: skip
    m = _REGION.search(text)
    india = m is None or "india" in m.group(1).lower()
    one = _meta(markup)
    return {"name": name, "website": f"https://{urlparse(best).hostname}",
            "one_liner": None if len(one) < 20 or one[:10] == "Founded in" else one[:300],
            "bucket": buckets.INDIA if india else buckets.ABROAD,
            "exited": bool(_EXITED.search(text)),
            "wanted": re.search(src.get("require", ""), text, re.I) is not None}  # fmt: skip


def read(http: httpx.Client, src: dict[str, Any], pause: float = PAUSE_S,
         ) -> tuple[list[registry.Found], dict[str, int]]:  # fmt: skip
    r = http.get(src["list_url"], follow_redirects=True)
    r.raise_for_status()
    _, _, links = web._parse(r.text, " ", " ")
    links += re.findall(r"<loc>\s*(https://[^<\s]+)", r.text)  # list_url may be a sitemap
    base = str(r.url)
    listed = {host_of(h) for h in links if h.startswith("http")}
    urls = detail_links(base, links, src)
    n = {"listed": len(urls), "failed": 0, "no_website": 0, "exited": 0, "elsewhere": 0}
    rows: list[dict[str, Any]] = []
    for u in urls:
        time.sleep(pause)
        try:
            d = http.get(u, follow_redirects=True)
        except httpx.HTTPError:
            n["failed"] += 1
            continue
        if d.status_code != 200:
            n["failed"] += 1
            continue
        row = parse_detail(u, d.text, src, listed)
        if row is None:
            n["no_website"] += 1
        elif row["exited"]:
            n["exited"] += 1
        elif not row["wanted"]:
            n["elsewhere"] += 1
        else:
            rows.append(row)
    # A "website" shared by several company pages is the investor's own link, not a company's.
    shared = {h for h, k in Counter(host_of(x["website"]) for x in rows).items() if k > 2}
    n["no_website"] += sum(host_of(x["website"]) in shared for x in rows)
    found = [registry.Found(name=x["name"], source="portfolio", website=x["website"],
                            locations=f"{src['label']} portfolio", location_bucket=x["bucket"],
                            one_liner=x["one_liner"])
             for x in rows if host_of(x["website"]) not in shared]  # fmt: skip
    return found, n


def _same_site_names(session: Session, found: list[registry.Found]) -> None:
    """A company we know under another spelling ("Qure AI"/"Qure.ai") keeps our name."""
    known = {host_of(w): n for w, n in session.execute(
        select(DiscoveredCompany.website, Company.name).join(
            Company, Company.id == DiscoveredCompany.company_id)
        .where(DiscoveredCompany.website.is_not(None)))}  # fmt: skip
    for f in found:
        f.name = known.get(host_of(f.website), f.name)


def discover(session: Session, cfg: Config, http: httpx.Client, settings: dict[str, Any], *,
             force: bool = False, pause: float = PAUSE_S) -> dict[str, Any]:  # fmt: skip
    out: dict[str, Any] = {}
    for src in settings.get("extra_sources", []):
        name = src["name"]
        since = utcnow() - timedelta(days=float(src.get("refresh_days", 30)))
        key = f"list:{name}"[:32]
        if not force and session.scalar(select(DiscoveryFetch.id).where(
                DiscoveryFetch.source == key, DiscoveryFetch.status == "ok",
                DiscoveryFetch.fetched_at >= since)):  # fmt: skip
            out[name] = "not due"
            continue
        try:
            found, n = read(http, src, pause and float(src.get("pause_s", pause)))
        except httpx.HTTPError as e:
            session.add(DiscoveryFetch(source=key, key=src["list_url"][:64], status="error",
                                       error=f"{type(e).__name__}: {e}"[:300]))  # fmt: skip
            session.commit()
            out[name] = f"error: {type(e).__name__}"
            continue
        _same_site_names(session, found)
        res = registry.add(session, cfg, found) if found else {"added": [], "known": []}
        ok = len(found) > n["failed"]  # mostly failed reads are tried again next run
        session.add(DiscoveryFetch(source=key, key=src["list_url"][:64], item_count=len(found),
                                   status="ok" if ok else "error"))  # fmt: skip
        out[name] = {**n, "usable": len(found), "added": len(res["added"]),
                     "already_known": len(res["known"])}  # fmt: skip
        session.commit()  # the next list takes minutes to read
    return out
