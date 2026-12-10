"""HN "Ask HN: Who is hiring?" (official APIs): Algolia search finds the latest thread by the
`whoishiring` account; Algolia's items endpoint returns the whole thread in one request.
Each top-level comment is parsed by rules (no AI). Posts are third-party text: stored locally
for contact proposals and signals, never sent to a free API. One fetch per thread (month);
a re-run is a no-op.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import Company, DiscoveryFetch, HnPost, utcnow
from ia.discovery import buckets, fetchcache, registry
from ia.opportunities import roles, web

ITEMS_URL = "https://hn.algolia.com/api/v1/items/{id}"
_TITLE = re.compile(r"^Ask HN: Who is hiring\? \((\w+) (\d{4})\)$")
_MONTHS = {m: i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July", "August", "September",
     "October", "November", "December"], 1)}  # fmt: skip
_INTERN = re.compile(r"\b(intern|interns|internship|internships)\b", re.I)
_NEWGRAD = re.compile(r"\b(new ?grads?|graduates?|junior|entry[- ]level)\b", re.I)
_REMOTE = re.compile(r"\bremote\b", re.I)
_ONSITE = re.compile(r"\b(onsite|on-site|in[- ]office|in person|hybrid)\b", re.I)
_URL = re.compile(r"https?://[^\s<>\"')]+")
_JOB_HOSTS = ("greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "ycombinator.com",
              "wellfound.com", "notion.site", "docs.google.com", "forms.gle", "linkedin.com",
              "bit.ly", "breezy.hr", "recruitee.com", "smartrecruiters.com", "jobs.")  # fmt: skip


def latest_thread(http: httpx.Client, settings: dict[str, Any]) -> tuple[int, str] | None:
    h = settings.get("hn", {})
    r = http.get(h.get("search_url", "https://hn.algolia.com/api/v1/search_by_date"),
                 params={"tags": f"story,author_{h.get('thread_author', 'whoishiring')}",
                         "hitsPerPage": 10})  # fmt: skip
    r.raise_for_status()
    for hit in r.json().get("hits", []):
        m = _TITLE.match(hit.get("title") or "")
        if m and m.group(1) in _MONTHS:
            return int(hit["objectID"]), f"{m.group(2)}-{_MONTHS[m.group(1)]:02d}"
    return None


def parse_comment(c: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any] | None:
    """Fields of one top-level comment, or None if it is empty/deleted."""
    html = c.get("text") or ""
    if not html.strip():
        return None
    text, _ = web.html_to_text(html.replace("<p>", "\n<p>"))
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return None
    header = lines[0]
    company = re.split(r"\s*[|–—-]\s+|\s*\|\s*", header, maxsplit=1)[0].strip()
    company = re.sub(r"\s*\(.*?\)\s*$", "", company).strip()[:120] or None
    urls = _URL.findall(text)
    site = next((u for u in urls if not any(j in (urlparse(u).hostname or "") or
                                            u.lower().find(j) >= 0 for j in _JOB_HOSTS)),
                None)  # fmt: skip
    b, why = buckets.bucket(header, [], settings, extra_text=text)
    if roles.is_india(text) and b != buckets.INDIA:
        b, why = buckets.INDIA, "India named in the post"
    return {
        "company": company, "header": header[:400], "text": text,
        "intern": bool(_INTERN.search(text)), "newgrad": bool(_NEWGRAD.search(text)),
        "remote": bool(_REMOTE.search(text)), "onsite": bool(_ONSITE.search(header)),
        "india": roles.is_india(text), "url": site, "bucket": b, "bucket_reason": why,
    }  # fmt: skip


def relevant(p: dict[str, Any]) -> bool:
    """Any company in the thread counts (owner, 2026-12-10): no intern or location condition.
    Only a post whose first line isn't a "Company | Role | ..." header is left out."""
    name = p["company"] or ""
    return "|" in p["header"] and 2 <= len(name) <= 60 and "http" not in name


def discover(session: Session, cfg: Config, http: httpx.Client, settings: dict[str, Any],
             *, thread: tuple[int, str] | None = None,
             items: dict[str, Any] | None = None) -> dict[str, Any]:  # fmt: skip
    if not settings.get("hn", {}).get("enabled", True):
        return {"status": "disabled"}
    thread = thread or latest_thread(http, settings)
    if thread is None:
        return {"status": "no thread found"}
    tid, month = thread
    done = session.scalar(select(DiscoveryFetch).where(
        DiscoveryFetch.source == "hn_thread", DiscoveryFetch.key == str(tid),
        DiscoveryFetch.status == "ok"))  # fmt: skip
    if done is not None and items is None:
        # Posts stored before the rule changed (or not linked yet) still become companies.
        res = _register(session, cfg, tid)
        return {"status": f"thread {tid} ({month}) already read", "added": res["added"]}
    if items is None:
        got = fetchcache.fetch(session, cfg, http, source="hn_thread", key=str(tid),
                               url=ITEMS_URL.format(id=tid))  # fmt: skip
        if got.raw is None:
            return {"status": f"error: {got.row.error}"}
        import json

        items = json.loads(got.raw)
        got.row.status = "ok"  # a thread is read once, even if identical to a previous one
    else:
        got = None
    cap = int(settings.get("hn", {}).get("max_comments", 600))
    stored = kept = 0
    for c in (items.get("children") or [])[:cap]:
        p = parse_comment(c, settings)
        if p is None or session.get(HnPost, int(c["id"])) is not None:
            continue
        ts = c.get("created_at_i")
        post = HnPost(id=int(c["id"]), thread_id=tid, month=month, text=p["text"],
                      posted_at=datetime.fromtimestamp(ts, UTC) if ts else None,
                      company_name=p["company"], header=p["header"], intern=p["intern"],
                      remote=p["remote"], onsite=p["onsite"], india=p["india"], url=p["url"],
                      location_bucket=p["bucket"], fetched_at=utcnow())  # fmt: skip
        session.add(post)
        stored += 1
        kept += relevant(p)
    if got is not None:
        got.row.item_count = stored
    session.flush()
    res = _register(session, cfg, tid)
    return {"status": f"thread {tid} ({month}): {stored} posts, {kept} relevant",
            "added": res["added"], "skipped": res.get("skipped", [])}


def _register(session: Session, cfg: Config, tid: int) -> dict[str, list[str]]:
    """Unlinked posts of a thread -> companies, then link posts to companies by name."""
    found: list[registry.Found] = []
    for post in session.scalars(select(HnPost).where(HnPost.thread_id == tid,
                                                     HnPost.company_id.is_(None))):  # fmt: skip
        p = {"company": post.company_name, "header": post.header or ""}
        if relevant(p):
            found.append(registry.Found(name=post.company_name or "", source="hn",
                                        website=post.url, locations=post.header,
                                        location_bucket=post.location_bucket or buckets.ABROAD,
                                        one_liner=p["header"][:200],
                                        is_hiring=True))  # fmt: skip
    res = registry.add(session, cfg, found) if found else {"added": [], "known": [],
                                                           "skipped": []}  # fmt: skip
    # Link posts to companies (by name) so signals and contact proposals can use them.
    for post in session.scalars(select(HnPost).where(HnPost.thread_id == tid,
                                                     HnPost.company_id.is_(None))):  # fmt: skip
        if post.company_name:
            cid = registry.existing_id(session, post.company_name)
            if cid and session.get(Company, cid) is not None:
                post.company_id = cid
    session.flush()
    return res
