"""Board probing: read a board the company's site links to (Keka only this way), or try
Greenhouse/Lever/Ashby slugs derived from the company's name and domain, and accept a board
only if it is verifiably the company's:
  - the company's own site links to that board, or
  - its postings mention the company's own domain.
A name match is not enough: on 2026-12-09 `ashby:apollo` (Apollo.io) matched "Apollo" for
an unrelated YC company. A board that answers but can't be verified is reported, never linked."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

import httpx

from ia.opportunities import boards

HOSTS = {"greenhouse": ("greenhouse.io",), "lever": ("lever.co",), "ashby": ("ashbyhq.com",)}


def slugs(name: str, website: str | None, n: int = 4) -> list[str]:
    out: list[str] = []
    base = re.sub(r"\(.*?\)", "", name).strip().lower()
    for s in (re.sub(r"[^a-z0-9]", "", base), re.sub(r"[^a-z0-9]+", "-", base).strip("-")):
        if s and s not in out:
            out.append(s)
    host = (urlparse(website or "").hostname or "").removeprefix("www.")
    if host:
        d = host.split(".")[0]
        for s in (d, host.replace(".", "")):
            if s and s not in out:
                out.append(s)
    return out[:n]


def linked_boards(links: list[str]) -> list[tuple[str, str]]:
    """(kind, token) of board URLs the company's own pages link to."""
    out: list[tuple[str, str]] = []
    pats = {
        "greenhouse": r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/"
                      r"(?:embed/job_board\?for=)?([A-Za-z0-9._-]+)",
        "lever": r"jobs\.(?:eu\.)?lever\.co/([A-Za-z0-9._-]+)",
        "ashby": r"jobs\.ashbyhq\.com/([A-Za-z0-9._%-]+)",
    }  # fmt: skip
    for h in links:
        for kind, pat in pats.items():
            m = re.search(pat, h)
            if m and (kind, m.group(1)) not in out:
                out.append((kind, m.group(1)))
    return out


def linked_keka(links: list[str], http: httpx.Client) -> str | None:
    """Token of a Keka careers page the company links to. The portal id is only in that page.
    Newer Keka pages carry no id; those stay unread."""
    host = next((m.group(1).lower() for h in links
                 if (m := re.match(r"https?://([a-z0-9-]+)\.keka\.com/careers\b", h, re.I))),
                None)  # fmt: skip
    if host is None:
        return None
    try:
        r = http.get(f"https://{host}.keka.com/careers/", follow_redirects=True)
    except httpx.HTTPError:
        return None
    m = re.search(r"/ats/documents/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/", r.text)
    return f"{host}/{m.group(1)}" if r.status_code == 200 and m else None


def _mentions_domain(postings: list[boards.Posting], website: str | None) -> bool:
    host = (urlparse(website or "").hostname or "").removeprefix("www.").lower()
    if not host:
        return False
    pat = re.compile(r"(?<![a-z0-9.-])(?:www\.)?" + re.escape(host) + r"(?![a-z0-9-])")
    return any(pat.search(f"{p.title}\n{p.text}".lower()) for p in postings[:20])


def probe(name: str, website: str | None, site_links: list[str], http: httpx.Client,
          settings: dict[str, Any]) -> dict[str, Any]:  # fmt: skip
    """{"board": {"kind", "token", "why"} | None, "tried": [...], "unverified": [...]}."""
    p = settings.get("probe", {})
    kinds = p.get("kinds", ["greenhouse", "lever", "ashby"])
    out: dict[str, Any] = {"board": None, "tried": [], "unverified": []}
    linked = linked_boards(site_links)
    if "keka" in kinds and (keka := linked_keka(site_links, http)):
        linked.append(("keka", keka))
    for kind, token in linked:
        if kind not in kinds:
            continue
        res = boards.fetch(kind, token, http)
        out["tried"].append(f"{kind}:{token} {res.status}")
        if res.status == "ok":
            out["board"] = {"kind": kind, "token": token, "why": "linked from the company site",
                            "jobs": len(res.postings)}  # fmt: skip
            return out
    for kind in kinds:
        if kind == "keka":
            continue  # its address needs the portal id, so it cannot be guessed
        for token in slugs(name, website, int(p.get("max_slugs", 4))):
            res = boards.fetch(kind, token, http)
            out["tried"].append(f"{kind}:{token} {res.status}")
            if res.status != "ok" or not res.postings:
                continue
            if _mentions_domain(res.postings, website):
                out["board"] = {"kind": kind, "token": token, "jobs": len(res.postings),
                                "why": "postings mention the company's domain"}  # fmt: skip
                return out
            out["unverified"].append(f"{kind}:{token} ({len(res.postings)} jobs)")
    return out
