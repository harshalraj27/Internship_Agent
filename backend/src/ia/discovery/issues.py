"""Open issues in target startups' public code that the owner could fix before writing to them
(decision 039). Read-only GitHub API calls about public repositories; nothing is posted, and
nothing about the owner is sent. Issue titles are untrusted text: shown, never followed.

Kept: open, nobody assigned, no pull request linked, nobody (the author or a recent comment) saying
they will fix it, in a repository that is active and written in a language the owner has a CONFIRMED
claim for. First the ones maintainers labelled for newcomers, then recent ones a maintainer opened.
The organisation must be the company's own: its login looks like the company's name, or its profile
links to its site.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote_plus

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import Company, CompanyTarget, DiscoveredCompany, Outreach, utcnow
from ia.discovery import contact_sources, contacts_auto, daily, fit
from ia.opportunities import scoring
from ia.profile import github

LABELS = ("good first issue", "good-first-issue", "help wanted", "help-wanted")
MAINTAINER = ("OWNER", "MEMBER", "COLLABORATOR")
ACTIVE = timedelta(days=90)  # repository pushed, or an unlabelled issue opened, within this
PER_COMPANY = 3
# Somebody says they are fixing it: the author, or a comment.
_CLAIMED = re.compile(
    r"\bI(?:['’]ll| will| can|['’]d| would| have|['’]m| am| plan)\b(?! not\b)[^.\n]{0,80}?"
    r"(?:\bPRs?\b|\bpull request|\bdraft\b|\bfix (?:ready|branch)"
    r"|\bwork(?:ing)? on (?:this|it|a fix)"
    r"|\btake (?:this|it|on|a (?:stab|shot|crack))\b|\bpick (?:this|it)\b"
    r"|\bgive (?:this|it) a (?:shot|try|go)\b)",
    re.I)


@dataclass
class Issue:
    company_id: str
    company: str
    title: str
    url: str
    why: str  # its newcomer label, or "opened by a maintainer"
    language: str
    stars: int
    comments: int
    opened: str
    contact: str  # what happened with this company so far


def _plain(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _own(api: github._Api, org: str, c: Company, domain: str | None) -> bool:
    a, names = _plain(org), {_plain(c.name), _plain((domain or "").split(".")[0])} - {""}
    if any(a == n or (len(n) >= 4 and n in a) for n in names):
        return True
    site = contacts_auto.company_domain(api.get(f"/orgs/{org}")[1].get("blog"))
    return bool(site) and site == domain


def _repos(api: github._Api, org: str, languages: set[str], now: datetime) -> dict[str, dict]:
    out = {}
    for r in api.get(f"/orgs/{org}/repos?type=public&sort=pushed&per_page=100")[1]:
        pushed = datetime.fromisoformat(r["pushed_at"].replace("Z", "+00:00"))
        if not r["fork"] and not r["archived"] and now - pushed <= ACTIVE and (
                (r["language"] or "").lower() in languages):  # fmt: skip
            out[r["full_name"].lower()] = r
    return out


def _search(api: github._Api, org: str, extra: str, pause: float) -> list[dict[str, Any]]:
    time.sleep(pause)  # search has its own limit per minute
    q = f"org:{org} is:issue is:open no:assignee -linked:pr archived:false {extra}".strip()
    return api.get(f"/search/issues?q={quote_plus(q)}&sort=updated&per_page=100")[1]["items"]


def _claimed(api: github._Api, i: dict[str, Any], since: str) -> bool:
    if _CLAIMED.search(i["body"] or ""):
        return True
    if not i["comments"]:
        return False
    path = i["repository_url"].removeprefix(github.API) + f"/issues/{i['number']}/comments"
    rows = api.get(f"{path}?since={since}T00:00:00Z&per_page=100")[1]
    return any(_CLAIMED.search(x["body"] or "") for x in rows)


def for_org(api: github._Api, c: Company, org: str, languages: set[str], contact: str, *,
            pause: float, now: datetime) -> list[Issue]:  # fmt: skip
    repos = _repos(api, org, languages, now)
    if not repos:
        return []
    found: dict[str, Issue] = {}
    since = (now - ACTIVE).strftime("%Y-%m-%d")

    def add(rows: list[dict[str, Any]], why: Any) -> None:
        for i in rows:
            r = repos.get(i["repository_url"].split("/repos/", 1)[1].lower())
            reason = why(i)
            if r is not None and reason and len(found) < PER_COMPANY and \
                    i["html_url"] not in found and not _claimed(api, i, since):  # fmt: skip
                found[i["html_url"]] = Issue(
                    c.id, c.name, i["title"], i["html_url"], reason, r["language"],
                    r["stargazers_count"], i["comments"], i["created_at"][:10], contact)

    labels = "label:" + ",".join(f'"{x}"' for x in LABELS)
    add(_search(api, org, labels, pause), lambda i: next(
        (x["name"] for x in i["labels"] if x["name"].lower() in LABELS), None))  # fmt: skip
    if len(found) < PER_COMPANY:
        add(_search(api, org, f"created:>={since}", pause), lambda i: (
            "opened by a maintainer" if i["author_association"] in MAINTAINER else None))
    return list(found.values())


def _contact(session: Session, c: Company) -> str:
    st = set(session.scalars(select(Outreach.status).where(Outreach.company_id == c.id)))
    return "replied" if "REPLIED" in st else "emailed" if "SENT" in st else "not emailed yet"


def find(session: Session, cfg: Config, http: httpx.Client, *, limit: int = 20,
         company: str | None = None, now: datetime | None = None,
         pause: float | None = None) -> Iterator[Issue]:  # fmt: skip
    """Issues of the `limit` best-fit companies with public code, company by company. On-site
    companies abroad count too: a pull request needs no visa."""
    now = now or utcnow()
    languages = scoring.load_profile(session, cfg).skills  # compared with GitHub's language names
    api = github._Api(cfg, http, {})
    if pause is None:
        pause = 2 if cfg.secret("GITHUB_TOKEN") else 6.5  # 30 or 10 searches a minute
    min_skills = daily.gates(cfg)["min_skills"]
    done = 0
    for cid in [company] if company else fit.order(session):
        c, m = session.get(Company, cid), session.get(DiscoveredCompany, cid)
        t = session.get(CompanyTarget, cid)
        if c is None or m is None or m.hidden or not (company or (
                t and fit.passes_skill_gate(fit.signals(t), min_skills))):  # fmt: skip
            continue
        known = (json.loads(m.links_json or "{}").get("company") or {}).get("github")
        orgs = contact_sources.github_logins([known]) if known else \
            contacts_auto.github_orgs(session, cid)  # fmt: skip
        domain = contacts_auto.company_domain(m.website)
        for org in orgs:
            try:
                if not _own(api, org, c, domain):
                    continue
                got = for_org(api, c, org, languages, _contact(session, c), pause=pause, now=now)
            except github.RateLimited:
                raise
            except github.GitHubError:  # not an organisation, renamed or gone: try the next
                continue
            yield from got
            done += 1
            break
        if done >= limit:
            return
