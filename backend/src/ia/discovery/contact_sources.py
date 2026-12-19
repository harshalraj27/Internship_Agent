"""Deeper, free contact search for the best-fit companies without a sendable address (owner,
2026-12-10). Same rules as contacts_auto: an address counts only if it appears verbatim in text
we fetched, on the company's own domain; nothing is guessed or assembled.

  YC page    founders, and the company's and founders' links (from the page's own data)
  site       home page + contact/about/team/careers pages
  GitHub     profiles linked from those pages (public profile email only), and the company
             org's profile email, README, SECURITY.md and CONTRIBUTING.md
  founders   personal websites linked from those pages (the host carries the founder's name)

LinkedIn and X addresses are kept as links for the owner and never fetched. A personal address is
a contact only when the founder published it on their own website or GitHub profile (owner,
2026-12-10). Any other address on another domain is only listed for the owner.
"""

from __future__ import annotations

import html
import json
import re
from datetime import timedelta
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import Company, CompanyPage, DiscoveredCompany, DiscoveryFetch, utcnow
from ia.discovery import contacts_auto as ca
from ia.discovery import sitepages
from ia.opportunities import web

NEVER_FETCH = ("linkedin.com", "x.com", "twitter.com", "facebook.com", "instagram.com",
               "unstop.com", "internshala.com", "youtube.com", "youtu.be", "crunchbase.com",
               "ycombinator.com", "medium.com", "t.co", "discord.gg", "discord.com")  # fmt: skip
_NOT_LOGINS = {"orgs", "features", "about", "login", "sponsors", "topics", "marketplace",
               "pricing", "apps", "collections", "settings", "enterprise"}  # fmt: skip
MAX_LOGINS = 5
MAX_PERSONAL_SITES = 4
ORG_FILES = ("README.md", "SECURITY.md", ".github/SECURITY.md", "CONTRIBUTING.md",
             ".github/CONTRIBUTING.md")  # fmt: skip


def host_of(url: str | None) -> str:
    return (urlparse(url or "").hostname or "").lower().removeprefix("www.")


def never_fetch(url: str) -> bool:
    h = host_of(url)
    return any(h == d or h.endswith("." + d) for d in NEVER_FETCH)


def _web_url(url: Any) -> str | None:
    u = str(url or "").strip()
    if u.startswith("http://"):
        u = "https://" + u[len("http://"):]
    return u if u.startswith("https://") and host_of(u) else None


def yc_links(markup: str) -> dict[str, Any]:
    """Founders and links from the JSON a YC company page carries in its data-page attribute."""
    out: dict[str, Any] = {"founders": [], "company": {}}
    m = re.search(r'data-page="([^"]+)"', markup)
    try:
        c = json.loads(html.unescape(m.group(1)))["props"]["company"] if m else {}
    except (ValueError, KeyError, TypeError):
        return out
    for k, src in (("github", "github_url"), ("x", "twitter_url"), ("linkedin", "linkedin_url")):
        if u := _web_url(c.get(src)):
            out["company"][k] = u
    for f in c.get("founders") or []:
        if not f.get("full_name") or f.get("is_active") is False:
            continue
        links = {k: u for k, src in (("x", "twitter_url"), ("linkedin", "linkedin_url"))
                 if (u := _web_url(f.get(src)))}  # fmt: skip
        out["founders"].append({"name": f["full_name"].strip(), "title": f.get("title") or "",
                                "links": links})  # fmt: skip
        out.setdefault("_bio_urls", []).extend(
            re.findall(r"https?://[^\s)\"'<>]+", f.get("founder_bio") or ""))
    return out


def github_logins(urls: list[str]) -> list[str]:
    out: list[str] = []
    for u in urls:
        if host_of(u) != "github.com":
            continue
        login = urlparse(u).path.strip("/").split("/")[0]
        if re.fullmatch(r"[A-Za-z0-9-]{1,39}", login) and login.lower() not in _NOT_LOGINS \
                and login.lower() not in [o.lower() for o in out]:  # fmt: skip
            out.append(login)
    return out


def personal_sites(urls: list[str], founders: list[str], own_domain: str | None) -> list[str]:
    """Links whose host carries a founder's name (shrisukhani.com, jha.dev)."""
    out: list[str] = []
    for u in urls:
        h = host_of(u)
        if not h or never_fetch(u) or h == "github.com" or \
                (own_domain and (h == own_domain or h.endswith("." + own_domain))):
            continue
        bare = re.sub(r"[^a-z]", "", h)
        for n in founders:
            parts = re.sub(r"[^a-z ]", "", n.lower()).split()
            if len(parts) < 2:
                continue
            named = parts[0] + parts[-1] in bare or parts[-1] + parts[0] in bare
            if not named and len(parts[-1]) >= 5:
                named = h.split(".")[0] == parts[-1]
            site = _web_url(u)
            if named and site and site not in out:
                out.append(site)
    return out[:MAX_PERSONAL_SITES]


def is_own(email: str, site: str, founder: str, *, only: bool) -> bool:
    """Is an address on a founder's site the founder's own: on that site's domain, carrying
    their name, or the only address there?"""
    local, _, dom = email.lower().partition("@")
    named = any(len(p) >= 4 and p in local for p in founder.lower().split())
    return only or named or dom == host_of(site)


def _gh(cfg: Config, http: httpx.Client, path: str, *, raw: bool = False) -> httpx.Response | None:
    tok = cfg.secrets().github_token
    if tok is None or not tok.get_secret_value().strip():
        return None
    r = http.get(f"{ca.GITHUB_API}{path}", headers={
        "Authorization": f"Bearer {tok.get_secret_value().strip()}",
        "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"})  # fmt: skip
    return r if r.status_code == 200 else None


def github_contacts(cfg: Config, http: httpx.Client, logins: list[str], founders: list[str],
                    ) -> tuple[list[ca.Seen], list[str], dict[str, str]]:  # fmt: skip
    """(addresses seen, org logins, founder name -> GitHub profile URL). A person counts only if
    their public profile name is a founder's."""
    seen: list[ca.Seen] = []
    orgs: list[str] = []
    people: dict[str, str] = {}
    by_name = {n.lower(): n for n in founders}
    for login in logins[:MAX_LOGINS]:
        r = _gh(cfg, http, f"/users/{login}")
        if r is None:
            continue
        u = r.json()
        url = f"https://github.com/{u.get('login') or login}"
        name, email = (u.get("name") or "").strip(), (u.get("email") or "").strip()
        if u.get("type") == "Organization":
            orgs.append(login)
        elif name.lower() in by_name:
            people[by_name[name.lower()]] = url
        else:
            continue
        if ca._ADDR.fullmatch(email):
            seen.append(ca.Seen(email, "github", url,
                                f"{name or login} (public GitHub profile email: {email})",
                                founder=by_name.get(name.lower())))  # fmt: skip
    for org in orgs[:1]:
        repos = _gh(cfg, http, f"/orgs/{org}/repos?type=public&sort=pushed&per_page=50")
        own = [x for x in (repos.json() if repos is not None else []) if not x.get("fork")]
        top = max(own, key=lambda x: x.get("stargazers_count", 0), default=None)
        files = [(".github", "profile/README.md"), (".github", "SECURITY.md"),
                 (".github", "CONTRIBUTING.md")]  # fmt: skip
        if top is not None:
            files += [(top["name"], f) for f in ORG_FILES]
        for repo, f in files:
            got = _gh(cfg, http, f"/repos/{org}/{repo}/contents/{f}", raw=True)
            if got is None:
                continue
            # Code blocks hold example addresses, not contacts.
            text = re.sub(r"(?ms)^\s*(```|~~~).*?^\s*\1", "", got.text[:200_000])
            for e, a, b in ca.addresses(text):
                seen.append(ca.Seen(e, "github", f"https://github.com/{org}/{repo}/blob/HEAD/{f}",
                                    ca.quote_around(text, a, b)))  # fmt: skip
    return seen, orgs, people


def deepen(session: Session, cfg: Config, cid: str, settings: dict[str, Any],
           http: httpx.Client) -> dict[str, Any]:  # fmt: skip
    """Look everywhere allowed for one company; stores its links. Returns propose()'s result."""
    c = session.get(Company, cid)
    meta = session.get(DiscoveredCompany, cid)
    if c is None or meta is None:
        return {"added": [], "named": [], "skipped": []}
    info: dict[str, Any] = {"founders": [], "company": {}}
    urls: list[str] = []
    if meta.yc_page:
        try:
            r = http.get(meta.yc_page, follow_redirects=True)
            if r.status_code == 200:
                info = yc_links(r.text)
                urls += info.pop("_bio_urls", [])
        except httpx.HTTPError:
            pass
    site = sitepages.read_site(c.name, meta.website, http)
    sitepages.store_site(session, c, site)
    session.commit()  # GitHub and founder sites are read next; pages are safe to store again
    urls += [u for u in site["links"] if u.startswith("http")]
    if info["company"].get("github"):
        urls.insert(0, info["company"]["github"])
    yc_text = "\n".join(session.scalars(select(CompanyPage.text).where(
        CompanyPage.company_id == cid, CompanyPage.url.like("%ycombinator.com/companies/%"))))
    if not info["founders"]:
        info["founders"] = [{"name": n, "title": r, "links": {}} for n, r in ca.founders(yc_text)]
    names = [f["name"] for f in info["founders"]]
    domain = ca.company_domain(meta.website or c.careers_url)

    logins = github_logins(urls) + [o for o in ca.github_orgs(session, cid)]
    seen, orgs, people = github_contacts(cfg, http, list(dict.fromkeys(logins)), names)
    if orgs:
        info["company"]["github"] = f"https://github.com/{orgs[0]}"
        if settings.get("contacts", {}).get("github_org_members", True):
            seen += ca.github_seen(cfg, http, orgs[0])
    else:
        # A repo or profile link we could not confirm as the company's org is not shown as one.
        info["company"].pop("github", None)
    for f in info["founders"]:
        if f["name"] in people:
            f["links"]["github"] = people[f["name"]]
    for u in personal_sites(urls, names, domain):
        p = web.fetch_page(u, http)
        if not p.ok or never_fetch(p.final_url):
            continue
        sitepages.with_mailtos(p)
        mine = [n for n in names if personal_sites([u], [n], domain)]
        found = ca.addresses(p.text)
        for e, a, b in found:
            seen.append(ca.Seen(e, "founder_site", u, ca.quote_around(p.text, a, b),
                                founder=mine[0] if len(mine) == 1 and is_own(
                                    e, u, mine[0], only=len({x[0].lower() for x in found}) == 1)
                                else None))  # fmt: skip
        for f in info["founders"]:
            if personal_sites([u], [f["name"]], domain):
                f["links"]["website"] = u
    info["elsewhere"] = list({s.email.lower(): {"email": s.email.lower(), "url": s.url}
                              for s in seen if not ca.on_domain(s.email, domain) and not s.founder
                              and (s.kind == "founder_site" or s.url in people.values())
                              }.values())[:5]  # fmt: skip
    meta.links_json = json.dumps(info)
    session.flush()
    return ca.propose(session, cfg, cid, settings, None, extra=seen)


def deepen_top(session: Session, cfg: Config, settings: dict[str, Any], http: httpx.Client,
               ids: list[str], *, retry_days: int = 30) -> dict[str, Any]:  # fmt: skip
    """deepen() the given companies, skipping ones done in the last `retry_days`."""
    since = utcnow() - timedelta(days=retry_days)
    recent = set(session.scalars(select(DiscoveryFetch.key).where(
        DiscoveryFetch.source == "contacts_deep", DiscoveryFetch.fetched_at >= since)))
    out: dict[str, Any] = {"companies": [], "added": [], "skipped": [], "errors": []}
    for cid in ids:
        if cid in recent:
            continue
        status = "ok"
        try:
            r = deepen(session, cfg, cid, settings, http)
            out["companies"].append(cid)
            out["added"] += [f"{cid}: {e}" for e in r["added"]]
            out["skipped"] += [f"{cid}: {e}" for e in r["skipped"]]
        except httpx.HTTPError as e:  # one company's network error must not stop the rest
            status = "error"
            out["errors"].append(f"{cid}: {type(e).__name__}")
        if status == "ok":
            session.add(DiscoveryFetch(source="contacts_deep", key=cid, status="ok"))
        session.commit()  # network between companies: don't hold the database
    return out
