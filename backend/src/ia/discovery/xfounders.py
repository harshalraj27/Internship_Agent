"""The "X founders" list (Today page + `ia x-founders`): target-domain companies not contacted
yet whose founders have an X profile link, so the owner can check DMs by hand.

Links come only from `DiscoveredCompany.links_json` (YC pages and company sites read earlier by
contact_sources.deepen, or `fetch_links` here: YC pages only, on the owner's command). X is
never fetched. `mark_sent` records a DM the
owner already sent: it adds an `x_dm` outreach in SENT, which takes the company off this list
and off the email queue."""

from __future__ import annotations

import json
import re
import time
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.config import Config
from ia.core.models import Company, CompanyTarget, Contact, DiscoveredCompany, Outreach, utcnow
from ia.discovery import contact_sources, fit
from ia.discovery.xassist import XError
from ia.outreach import defaults

TOP = 30
_LOCATION = {"INDIA": 0, "REMOTE_FRIENDLY": 0, "ABROAD_ONSITE": 2}  # unknown: 1
_NOT_PROFILES = {"home", "i", "intent", "search", "share", "hashtag", "explore", "login"}


def profile_url(url: str | None) -> str | None:
    """https://x.com/<handle> for an X/Twitter profile link, else None."""
    try:
        p = urlsplit((url or "").strip())
        host = (p.hostname or "").lower().removeprefix("www.").removeprefix("mobile.")
    except ValueError:
        return None
    m = re.fullmatch(r"/@?([A-Za-z0-9_]{1,15})/?", p.path)
    if p.scheme not in ("http", "https") or host not in ("x.com", "twitter.com") or not m \
            or m.group(1).lower() in _NOT_PROFILES:  # fmt: skip
        return None
    return f"https://x.com/{m.group(1)}"


def founders(meta: DiscoveredCompany) -> list[dict[str, Any]]:
    """Every stored founder; `x` is None when no profile link was stored. `company_account`
    marks a link that is the company's own account, not the person's."""
    info = json.loads(meta.links_json or "{}")
    own = (profile_url(info.get("company", {}).get("x")) or "").lower()
    out = []
    for f in info.get("founders", []):
        x = profile_url(f.get("links", {}).get("x"))
        out.append({"name": f["name"], "role": f.get("title") or "", "x": x,
                    "company_account": bool(x) and x.lower() == own})  # fmt: skip
    return out


def listing(session: Session, cfg: Config, n: int = TOP) -> dict[str, Any]:
    """{"items": the top n, "available": all with an X link, "no_x_link": uncontacted target
    companies with none stored}. India/remote first, then by fit."""
    from ia.discovery import daily

    done = daily.contacted_companies(session)  # any outreach, or hidden by the owner
    rows = session.execute(select(CompanyTarget, Company, DiscoveredCompany).join(
        Company, Company.id == CompanyTarget.company_id).outerjoin(
        DiscoveredCompany, DiscoveredCompany.company_id == Company.id).where(
        CompanyTarget.flag == "speculative", Company.removed_at.is_(None)))  # fmt: skip
    found, no_link = [], 0
    for t, c, m in rows:
        if daily.target_domain(t) is None or c.id.lower() in done or c.name.lower() in done:
            continue
        people = founders(m) if m else []
        if not any(f["x"] for f in people):
            no_link += 1
            continue
        found.append((t, c, m, people))
    found.sort(key=lambda r: (_LOCATION.get(r[2].location_bucket, 1), fit.key(r[0])))
    items = [{"company": c.id, "name": c.name, "one_liner": m.one_liner or "",
              "domain": daily.target_domain(t), "location": m.location_bucket,
              "skills": daily.skills_matched(t),
              "lead_project": defaults.lead_project(session, cfg, c.id),
              "founders": people} for t, c, m, people in found[:n]]  # fmt: skip
    return {"items": items, "available": len(found), "no_x_link": no_link}


def fetch_links(session: Session, http: httpx.Client, *, pause: float = 1.0) -> dict[str, Any]:
    """Read the YC page of each uncontacted India/remote target company with no stored links
    and keep its founders' links. Commits per company; stops if YC refuses (403/429)."""
    from ia.discovery import daily

    done = daily.contacted_companies(session)
    rows = session.execute(select(CompanyTarget, Company, DiscoveredCompany).join(
        Company, Company.id == CompanyTarget.company_id).join(
        DiscoveredCompany, DiscoveredCompany.company_id == Company.id).where(
        CompanyTarget.flag == "speculative", Company.removed_at.is_(None),
        DiscoveredCompany.links_json.is_(None), DiscoveredCompany.yc_page.is_not(None),
        DiscoveredCompany.location_bucket.in_(("INDIA", "REMOTE_FRIENDLY")))).all()  # fmt: skip
    todo = [(t, c, m) for t, c, m in rows if daily.target_domain(t) is not None
            and c.id.lower() not in done and c.name.lower() not in done
            and contact_sources.host_of(m.yc_page) == "ycombinator.com"]  # fmt: skip
    todo.sort(key=lambda r: (r[2].location_bucket != "INDIA", fit.key(r[0])))
    todo = [m for _, _, m in todo]
    out: dict[str, Any] = {"todo": len(todo), "stored": 0, "with_x": 0, "no_founders": [],
                           "failed": [], "stopped": None}  # fmt: skip
    for i, m in enumerate(todo):
        if i:
            time.sleep(pause)
        try:
            r = http.get(m.yc_page, follow_redirects=True)  # type: ignore[arg-type]
        except httpx.HTTPError as e:
            out["failed"].append(f"{m.company_id}: {type(e).__name__}")
            continue
        if r.status_code in (403, 429):
            out["stopped"] = f"HTTP {r.status_code} at {m.company_id}"
            break
        if r.status_code != 200 or contact_sources.host_of(str(r.url)) != "ycombinator.com":
            out["failed"].append(f"{m.company_id}: HTTP {r.status_code}")
            continue
        info = contact_sources.yc_links(r.text)
        info.pop("_bio_urls", None)
        info["company"].pop("github", None)  # shown only once confirmed (deepen)
        if not info["founders"]:
            out["no_founders"].append(m.company_id)
            continue
        m.links_json = json.dumps(info)
        out["stored"] += 1
        out["with_x"] += any(f["x"] for f in founders(m))
        session.commit()
    return out


def mark_sent(session: Session, company_id: str, founder: str) -> Outreach:
    """The owner already DMed this founder in X. Counts toward today's cap but is never refused
    by it: the message is out, and not recording it would let the company be emailed too."""
    c, m = session.get(Company, company_id), session.get(DiscoveredCompany, company_id)
    if c is None or m is None:
        raise XError(f"no company {company_id} with stored founders")
    f = next((x for x in founders(m) if x["name"].lower() == founder.strip().lower()), None)
    if f is None or f["x"] is None:
        raise XError(f"no founder {founder!r} with an X profile at {company_id}")
    contact = session.scalar(select(Contact).where(
        Contact.company_id == company_id, func.lower(Contact.name) == f["name"].lower())
        .order_by(Contact.id))  # fmt: skip
    if contact is None:
        contact = Contact(name=f["name"], email=None, role=f["role"] or None,
                          company_id=c.id, company_name=c.name, greet_as=f["name"].split()[0],
                          source="x_profile", source_url=f["x"],
                          found_on=utcnow().strftime("%Y-%m-%d"), status="active",
                          origin="owner", priority=20)  # fmt: skip
        session.add(contact)
        session.flush()
    if contact.status == "blacklisted":
        raise XError(f"contact {contact.id} is blacklisted")
    old = session.scalar(select(Outreach).where(Outreach.contact_id == contact.id,
                                                Outreach.kind == "x_dm"))  # fmt: skip
    if old is not None:
        raise XError(f"already outreach {old.id} ({old.status}) for {f['name']}")
    now = utcnow()
    o = Outreach(kind="x_dm", company_id=c.id, company_name=c.name, contact_id=contact.id,
                 status="SENT", compose_attempts=0, send_attempted_at=now, sent_at=now)
    session.add(o)
    session.flush()
    audit.record(session, actor="owner", action="x_dm_sent", entity_type="outreach",
                 entity_id=str(o.id), after="SENT",
                 details={"company": c.id, "contact": contact.id, "x": f["x"]})  # fmt: skip
    return o
