"""Company favicons (dashboard step 10): fetched only from the company's own website, cached in
data/favicons/, served from the cache. Never a third-party favicon service (that would tell it
every company you look at), and the dashboard never triggers a fetch: `ia favicons` does.

Rules:
- The site is the company's `website` (discovered metadata, else companies.yaml `website`).
- Only https, and only that host or a subdomain of it, after redirects. An icon on a CDN or any
  other host is skipped, so the request goes nowhere but the company's own site.
- The homepage's <link rel="icon"> (or apple-touch-icon) is tried first, then /favicon.ico.
- Kept only if the bytes are PNG, ICO, GIF, JPEG or WebP and at most MAX_BYTES. SVG is skipped
  (it can carry scripts).
- One small index (index.json) records what was tried, so a site without an icon is not asked
  again for RETRY_DAYS days.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import Company, DiscoveredCompany, utcnow
from ia.opportunities.web import USER_AGENT

MAX_BYTES = 100_000
RETRY_DAYS = 30
MAGIC = {
    b"\x89PNG\r\n\x1a\n": "png",
    b"\x00\x00\x01\x00": "ico",
    b"GIF87a": "gif",
    b"GIF89a": "gif",
    b"\xff\xd8\xff": "jpg",
}
MIME = {"png": "image/png", "ico": "image/x-icon", "gif": "image/gif", "jpg": "image/jpeg",
        "webp": "image/webp"}  # fmt: skip


def folder(cfg: Config) -> Path:
    return Path(cfg.data_dir) / "favicons"


def _index_path(cfg: Config) -> Path:
    return folder(cfg) / "index.json"


def read_index(cfg: Config) -> dict[str, Any]:
    try:
        d = json.loads(_index_path(cfg).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_index(cfg: Config, idx: dict[str, Any]) -> None:
    folder(cfg).mkdir(parents=True, exist_ok=True)
    _index_path(cfg).write_text(json.dumps(idx, indent=1, sort_keys=True), encoding="utf-8")


def kind(raw: bytes) -> str | None:
    """The image type from its first bytes, or None (SVG, HTML and anything else)."""
    for sig, k in MAGIC.items():
        if raw.startswith(sig):
            return k
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    return None


def cached(cfg: Config, company_id: str) -> tuple[Path, str] | None:
    """(file, mime type) if this company's icon is cached."""
    e = read_index(cfg).get(company_id)
    if not e or not e.get("file"):
        return None
    p = folder(cfg) / e["file"]
    if not p.is_file() or p.parent != folder(cfg):
        return None
    return p, MIME.get(p.suffix.lstrip("."), "application/octet-stream")


def website(session: Session, c: Company) -> str | None:
    dc = session.get(DiscoveredCompany, c.id)
    if dc and dc.website:
        return dc.website
    try:
        entry = json.loads(c.entry_json or "{}")
    except ValueError:
        return None
    w = entry.get("website") if isinstance(entry, dict) else None
    return w if isinstance(w, str) else None


def own_site(site: str, url: str) -> bool:
    """https, and the site's host (without www.) or a subdomain of it."""
    host = (urlparse(site).hostname or "").lower().removeprefix("www.")
    p = urlparse(url)
    h = (p.hostname or "").lower()
    return bool(host) and p.scheme == "https" and (h.removeprefix("www.") == host
                                                   or h.endswith("." + host))  # fmt: skip


class _Icons(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.hrefs: list[tuple[int, str]] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag != "link":
            return
        a = {k.lower(): (v or "") for k, v in attrs}
        rel = a.get("rel", "").lower().split()
        href = a.get("href", "").strip()
        if not href or href.startswith("data:"):
            return
        if "icon" in rel:
            # prefer PNG of a reasonable size; .svg is skipped later by its bytes
            self.hrefs.append((0 if "png" in a.get("type", "") or href.endswith(".png") else 1,
                               href))  # fmt: skip
        elif "apple-touch-icon" in rel:
            self.hrefs.append((2, href))


def icon_urls(base: str, markup: str) -> list[str]:
    p = _Icons()
    try:
        p.feed(markup)
    except Exception:  # noqa: BLE001  (broken HTML: fall back to /favicon.ico)
        pass
    out = [urljoin(base, h) for _, h in sorted(p.hrefs, key=lambda x: x[0])]
    return [u for u in dict.fromkeys(out) if own_site(base, u)]


@dataclass
class Result:
    company_id: str
    status: str  # ok | none | no_site | skipped
    url: str | None = None
    note: str | None = None


def _get(http: httpx.Client, site: str, url: str, limit: int) -> httpx.Response | None:
    """GET that refuses to leave the company's site, following redirects by hand."""
    for _ in range(4):
        if not own_site(site, url):
            return None
        r = http.get(url, follow_redirects=False)
        if r.is_redirect and r.headers.get("location"):
            url = urljoin(url, r.headers["location"])
            continue
        if r.status_code != 200 or len(r.content) > limit:
            return None
        return r
    return None


def fetch_one(session: Session, cfg: Config, http: httpx.Client, company_id: str, *,
              force: bool = False, now: datetime | None = None) -> Result:  # fmt: skip
    now = now or utcnow()
    idx = read_index(cfg)
    prev = idx.get(company_id)
    if prev and not force:
        when = datetime.fromisoformat(prev["at"])
        if prev.get("file") or now - when < timedelta(days=RETRY_DAYS):
            return Result(company_id, "skipped", prev.get("url"))
    c = session.get(Company, company_id)
    site = website(session, c) if c else None
    if not site:
        return Result(company_id, "no_site")
    if not site.startswith("http"):
        site = "https://" + site
    site = "https://" + site.split("://", 1)[1]  # https only
    tried: list[str] = []
    try:
        home = _get(http, site, site, 2_000_000)
        cands = icon_urls(str(home.url), home.text) if home is not None else []
        cands.append(urljoin(site, "/favicon.ico"))
        for u in dict.fromkeys(cands):
            tried.append(u)
            r = _get(http, site, u, MAX_BYTES)
            k = kind(r.content) if r is not None else None
            if r is None or k is None:
                continue
            name = f"{company_id}.{k}"
            if "/" in name or "\\" in name or name.startswith("."):
                break
            folder(cfg).mkdir(parents=True, exist_ok=True)
            (folder(cfg) / name).write_bytes(r.content)
            idx[company_id] = {"at": now.isoformat(), "url": u, "file": name}
            _write_index(cfg, idx)
            return Result(company_id, "ok", u)
    except httpx.HTTPError as e:
        idx[company_id] = {"at": now.isoformat(), "url": None, "file": None,
                           "note": type(e).__name__}  # fmt: skip
        _write_index(cfg, idx)
        return Result(company_id, "none", note=type(e).__name__)
    idx[company_id] = {"at": now.isoformat(), "url": None, "file": None,
                       "note": f"no usable icon ({len(tried)} tried)"}  # fmt: skip
    _write_index(cfg, idx)
    return Result(company_id, "none", note=f"{len(tried)} tried")


def candidates(session: Session, cfg: Config, limit: int) -> list[str]:
    """Who to fetch first: companies you contacted, then the best fit (map order); skips ones
    cached or tried in the last RETRY_DAYS days."""
    from sqlalchemy import select

    from ia.core.models import Outreach
    from ia.discovery import fit

    idx = read_index(cfg)
    now = utcnow()

    def due(cid: str) -> bool:
        e = idx.get(cid)
        return not e or (not e.get("file")
                         and now - datetime.fromisoformat(e["at"]) >= timedelta(days=RETRY_DAYS))

    first = [cid for cid in session.scalars(select(Outreach.company_id).distinct()) if cid]
    out = [cid for cid in dict.fromkeys(first + fit.order(session)) if due(cid)]
    return out[:limit]


def client() -> httpx.Client:
    return httpx.Client(timeout=10, headers={"User-Agent": USER_AGENT})
