"""Automatic contact proposals (Phase 4 step 3). Never guesses or builds an address:

  address  only an address that appears verbatim in text we fetched (a company page, including
           its mailto links, an HN post, or a GitHub public profile). Accepted automatically,
           with evidence: URL, the exact text around it, fetched_at.
  domain   the address must be on the company's own domain exactly; other and sub-domains
           (demo addresses like x@demo.company.com) are skipped. One exception (owner,
           2026-12-10): an address a founder published on their own website or GitHub profile,
           linked from the YC page or the company site (contact_sources.py).
  excluded support@, billing@, privacy@, ... (config); press@ only as a last resort when it is
           the only address and the page invites general contact.
  names    founder names from the YC page. A name without an address is stored as `proposed`
           and is not sendable. An address whose local part is a founder's first name
           (madhav@vahan.ai, founder "Madhav Krishna") gets that founder's name.
  greeting "Hi <first name>," for a named person; "Hi <Company> team," for a shared inbox.
  priority lower first (config contacts.priority): named founder, founders@, careers@, ...
  context  the evidence quote around the address must be neutral or about hiring/founders. If
           it names an off-topic term (customers, sales, demo, support, introductions, ...;
           config contacts.off_topic_terms) the contact gets off_topic_priority and a note, and
           `ia daily` never queues it.
Obfuscated addresses ("jobs [at] x [dot] com") are not de-obfuscated: that would be
constructing an address.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.config import Config
from ia.core.models import (
    Company,
    CompanyPage,
    CompanyTarget,
    Contact,
    ContactEvidence,
    DiscoveredCompany,
    HnPost,
    utcnow,
)

_ADDR = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"
)
_ROLE = re.compile(r"\b(co-?founder|founder|ceo|cto|coo|cpo|chief)\b", re.I)
_NAME = re.compile(r"^[A-Z][A-Za-z'.-]+(?: [A-Z][A-Za-z'.-]+){1,3}$")
_FOUNDERS_HEAD = re.compile(r"^(active )?founders$", re.I)
GITHUB_API = "https://api.github.com"


@dataclass
class Seen:
    email: str
    kind: str  # page | hn_post | github
    url: str
    quote: str
    page_id: int | None = None
    hn_post_id: int | None = None
    general_contact: bool = False
    founder: str | None = None  # set when a founder published it themselves (contact_sources)


def company_domain(website: str | None) -> str | None:
    host = (urlparse(website or "").hostname or "").lower().removeprefix("www.")
    return host or None


def on_domain(email: str, domain: str | None) -> bool:
    d = email.rsplit("@", 1)[-1].lower()
    return bool(domain) and d == domain  # subdomains are often demo/system addresses


def quote_around(text: str, start: int, end: int, width: int = 80) -> str:
    return text[max(0, start - width):min(len(text), end + width)].strip()


def addresses(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(0).rstrip("."), m.start(), m.end()) for m in _ADDR.finditer(text or "")]


def founders(yc_text: str) -> list[tuple[str, str]]:
    """(name, role line) pairs from a YC company page's "Active Founders" block."""
    lines = [ln.strip() for ln in (yc_text or "").splitlines() if ln.strip()]
    out: list[tuple[str, str]] = []
    for i, ln in enumerate(lines):
        if not _FOUNDERS_HEAD.match(ln):
            continue
        for j in range(i + 1, min(i + 60, len(lines) - 1)):
            name, role = lines[j], lines[j + 1]
            if _NAME.match(name) and _ROLE.search(role) and len(role) < 80:
                if name not in [n for n, _ in out]:
                    out.append((name, role))
        break
    return out


def own_context(quote: str, email: str | None) -> str:
    """The part of a quote that belongs to this address: back to the previous address, and
    forward to the end of the sentence/line or the next address (whose label isn't ours)."""
    i = quote.lower().find((email or "").lower()) if email else -1
    if i < 0:
        return quote
    before, after = quote[:i], quote[i + len(email or ""):]
    # "Email links:" is the line sitepages appends (mailto links); text above it is unrelated.
    before = before.rsplit("Email links:", 1)[-1]
    prev = list(_ADDR.finditer(before))
    if prev:
        before = before[prev[-1].end():]
    stop = re.search(rf"[.!?](?:\s|$)|\n|{_ADDR.pattern}", after)
    return before + " " + (after[:stop.start()] if stop else after)


def off_topic(quote: str | None, settings: dict[str, Any], email: str | None = None) -> str | None:
    """The first off-topic term in the text around an address, or None if it is neutral."""
    terms = settings.get("contacts", {}).get("off_topic_terms", [])
    text = own_context(quote or "", email)
    # Addresses and links are not context: "sales" in hi@sales.example says nothing.
    text = re.sub(r"https?://\S+|www\.\S+", " ", _ADDR.sub(" ", text)).lower()
    for term in sorted(terms, key=len, reverse=True):
        end = r"[a-z]*" if term.endswith("*") else r"(?![a-z])"  # "fraud*" = fraudulent too
        if re.search(rf"(?<![a-z]){re.escape(term.lower().rstrip('*'))}{end}", text):
            return term
    return None


_NOT_COMPANY_HOSTS = ("ycombinator.com", "github.com")
_CAREERS = re.compile(r"^(careers?|jobs?|join|join-us|joinus|hiring|openings|open-positions|"
                      r"vacancies|work-with-us)$")  # fmt: skip


def url_off_topic(url: str | None, settings: dict[str, Any]) -> str | None:
    """Off-topic term in the path of a company page (/company/fraudulent-recruitment)."""
    p = urlparse(url or "")
    if (p.hostname or "").endswith(_NOT_COMPANY_HOSTS):
        return None
    return off_topic(re.sub(r"[^A-Za-z]+", " ", p.path), settings)


def is_careers_url(url: str | None) -> bool:
    p = urlparse(url or "")
    parts = [re.sub(r"\.(html?|php|aspx?)$", "", x) for x in p.path.lower().split("/")]
    parts.append((p.hostname or "").split(".")[0])
    return not (p.hostname or "").endswith(_NOT_COMPANY_HOSTS) and any(
        _CAREERS.match(x) for x in parts)  # fmt: skip


def on_careers_page(session: Session, contact: Contact) -> bool:
    """The address appears verbatim on one of the company's careers/jobs/join pages."""
    return any(is_careers_url(url) and contact.email in
               [e.lower() for e, _, _ in addresses(text)]
               for url, text in session.execute(select(CompanyPage.url, CompanyPage.text).where(
                   CompanyPage.company_id == contact.company_id,
                   CompanyPage.status != "rejected")))  # fmt: skip


def is_excluded(local: str, settings: dict[str, Any]) -> bool:
    """support@, and mixed inboxes such as billing-support@ or customer.care@. Words of up to three
    letters count only as the whole name: "dev.patel@" is a person."""
    words = {x.lower() for x in settings.get("contacts", {}).get("excluded_locals", [])}
    return local in words or any(len(p) > 3 and p in words for p in re.split(r"[-._]", local))


def low_reason(session: Session, contact: Contact, settings: dict[str, Any]) -> str | None:
    """Why an auto contact is low priority and never auto-queued, or None. Contacts the owner
    added are never flagged."""
    if contact.origin != "auto":
        return None
    for q, url in session.execute(select(ContactEvidence.quote, ContactEvidence.url).where(
            ContactEvidence.contact_id == contact.id)):  # fmt: skip
        if term := off_topic(q, settings, contact.email):
            return f"mentions '{term}'"
        if term := url_off_topic(url, settings):
            return f"page address mentions '{term}'"
    local = (contact.email or "").split("@", 1)[0].split("+", 1)[0]
    cs = settings.get("contacts", {})
    if is_excluded(local, settings) and local not in cs.get("press_fallback_locals", []):
        # added before this inbox was on the list (or before plus-tags were understood)
        return f"excluded inbox ({local}@)"
    generic = settings.get("contacts", {}).get("generic_locals", [])
    if local in generic and is_shared(contact) and not on_careers_page(session, contact) \
            and not small_target(session, contact.company_id, settings):  # fmt: skip
        return f"generic inbox ({local}@)"
    return None


def is_shared(contact: Contact) -> bool:
    """An auto contact named after its inbox ("Acme (hello@)"), not after a person."""
    local = (contact.email or "").split("@", 1)[0]
    return bool(contact.email) and contact.name.endswith(f"({local}@)")


def small_target(session: Session, company_id: str | None, settings: dict[str, Any]) -> bool:
    """A company in the owner's target domains with a KNOWN team size up to
    contacts.generic_ok_team_size: its hello@/contact@/info@ is likely read by a founder."""
    t = session.get(CompanyTarget, company_id) if company_id else None
    m = session.get(DiscoveredCompany, company_id) if company_id else None
    limit = int(settings.get("contacts", {}).get("generic_ok_team_size", 0))
    if t is None or m is None or not m.team_size or m.team_size > limit:
        return False
    return bool(json.loads(t.signals_json or "{}").get("_domain", {}).get("target"))


def founder_greeting(session: Session, company_id: str | None) -> str | None:
    """"Ruben and Alexis" for a shared inbox, when 1-3 founders are known."""
    m = session.get(DiscoveredCompany, company_id) if company_id else None
    info = json.loads(m.links_json or "{}") if m else {}
    names = [f["name"] for f in info.get("founders", [])] or list(session.scalars(
        select(Contact.name).where(Contact.company_id == company_id, Contact.origin == "auto",
                                   Contact.status == "proposed")))  # fmt: skip
    first = list(dict.fromkeys(n.split()[0] for n in names if n.split()))
    if not 1 <= len(first) <= 3:
        return None
    return first[0] if len(first) == 1 else f"{', '.join(first[:-1])} and {first[-1]}"


_PROFILE = re.compile(r"^(.{2,60}?) \(public GitHub profile email: ")


def named_person(email: str, quote: str, settings: dict[str, Any]) -> str | None:
    """Whose address it is, when the source itself says so: a GitHub profile's name that the
    address also carries (Charles -> charles@). Never worked out from the address alone."""
    cs = settings.get("contacts", {})
    local = email.lower().split("@", 1)[0].split("+", 1)[0]
    m = _PROFILE.match(quote or "")
    if m is None or local in {*cs.get("generic_locals", []), *cs.get("shared_locals", [])}:
        return None
    name = m.group(1).strip()
    words = [w for w in re.findall(r"[^\W\d_]+", name.lower()) if len(w) >= 3]
    if not words or not name[0].isupper():
        return None
    parts = re.split(r"[._-]", local)
    return name if words[0] in parts or (len(words) > 1 and words[-1] in local) else None


def greet_named_person(session: Session, contact: Contact, settings: dict[str, Any]) -> None:
    if contact.origin != "auto" or not is_shared(contact):
        return
    if contact.email.split("@", 1)[0] == _slug(contact.company_name):
        return  # an inbox named after the company (acme@acme.com)
    for q in session.scalars(select(ContactEvidence.quote).where(
            ContactEvidence.contact_id == contact.id)):  # fmt: skip
        if name := named_person(contact.email, q, settings):
            contact.name, contact.greet_as = name, name.split()[0]
            audit.record(session, actor="system", action="contact_named", entity_type="contact",
                         entity_id=str(contact.id), after=contact.greet_as)  # fmt: skip
            return


def _slug(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def greet_founders(session: Session, contact: Contact, settings: dict[str, Any]) -> None:
    """Names the founders at a small target company's inbox, only when the inbox is a known
    shared one: charles@ may be a person we don't know, so it keeps the team greeting."""
    local = (contact.email or "").split("@", 1)[0]
    cs = settings.get("contacts", {})
    shared = {*cs.get("generic_locals", []), *cs.get("shared_locals", [])}
    if contact.origin != "auto" or contact.greet_as != f"{contact.company_name} team" or \
            local not in shared or not small_target(session, contact.company_id, settings):
        return
    contact.greet_as = founder_greeting(session, contact.company_id) or contact.greet_as


def recheck_context(session: Session, settings: dict[str, Any]) -> list[str]:
    """Apply the context check to auto contacts added before it existed (idempotent)."""
    low = int(settings.get("contacts", {}).get("off_topic_priority", 95))
    out: list[str] = []
    for c in session.scalars(select(Contact).where(Contact.origin == "auto",
                                                   Contact.email.is_not(None))):  # fmt: skip
        why = low_reason(session, c, settings)
        if why is None:
            note = c.relevance_note or ""
            if (c.priority or 0) >= low and "low priority: generic inbox" in note:
                # Allowed since (small target-domain company, or now on a careers page).
                c.relevance_note = re.sub(r"(; )?low priority: generic inbox \([^)]*\)", "",
                                          note) or None  # fmt: skip
                c.priority = priority((c.email or "").split("@", 1)[0], settings, False)
                audit.record(session, actor="system", action="contact_inbox_allowed",
                             entity_type="contact", entity_id=str(c.id),
                             after=str(c.priority))  # fmt: skip
            greet_named_person(session, c, settings)
            greet_founders(session, c, settings)
            continue
        if (c.priority or 0) >= low:
            continue
        before = c.priority
        c.priority = low
        c.relevance_note = "; ".join(x for x in (c.relevance_note, f"low priority: {why}") if x)
        audit.record(session, actor="system", action="contact_context_low",
                     entity_type="contact", entity_id=str(c.id), before=str(before),
                     after=str(low), details={"why": why})  # fmt: skip
        out.append(f"{c.id} {c.email}: {why}")
    session.flush()
    return out


def priority(local: str, settings: dict[str, Any], named: bool) -> int:
    pr = settings.get("contacts", {}).get("priority", {})
    if named:
        return int(pr.get("founder_named", 10))
    return int(pr.get(local.lower(), pr.get("other", 60)))


def collect(session: Session, company_id: str, settings: dict[str, Any]) -> list[Seen]:
    """Every verbatim address in this company's stored pages and HN posts."""
    phrases = [p.lower() for p in settings.get("contacts", {}).get("general_contact_phrases", [])]
    out: list[Seen] = []
    q = select(CompanyPage).where(CompanyPage.company_id == company_id,
                                  CompanyPage.status != "rejected")  # fmt: skip
    for p in session.scalars(q):
        general = any(ph in (p.text or "").lower() for ph in phrases)
        for e, a, b in addresses(p.text):
            out.append(Seen(e, "page", p.url, quote_around(p.text, a, b), page_id=p.id,
                            general_contact=general))  # fmt: skip
    for h in session.scalars(select(HnPost).where(HnPost.company_id == company_id)):
        for e, a, b in addresses(h.text):
            out.append(Seen(e, "hn_post", f"https://news.ycombinator.com/item?id={h.id}",
                            quote_around(h.text, a, b), hn_post_id=h.id))  # fmt: skip
    return out


def github_orgs(session: Session, company_id: str) -> list[str]:
    """GitHub orgs the company's own pages link to (github.com/<org>)."""
    orgs: list[str] = []
    for text in session.scalars(select(CompanyPage.text).where(
            CompanyPage.company_id == company_id, CompanyPage.status != "rejected")):  # fmt: skip
        for m in re.finditer(r"github\.com/([A-Za-z0-9-]{1,39})(?![A-Za-z0-9-])", text or ""):
            o = m.group(1)
            if o.lower() not in {"orgs", "features", "about", "login", "sponsors", "topics"} and \
                    o not in orgs:  # fmt: skip
                orgs.append(o)
    return orgs[:2]


def github_seen(cfg: Config, http: httpx.Client, org: str, max_members: int = 30) -> list[Seen]:
    """Public emails on public profiles of an org's public members. Needs GITHUB_TOKEN."""
    tok = cfg.secrets().github_token
    if tok is None or not tok.get_secret_value().strip():
        return []
    h = {"Authorization": f"Bearer {tok.get_secret_value().strip()}",
         "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}  # fmt: skip
    r = http.get(f"{GITHUB_API}/orgs/{org}/public_members", headers=h,
                 params={"per_page": max_members})  # fmt: skip
    if r.status_code != 200:
        return []
    out: list[Seen] = []
    for m in r.json()[:max_members]:
        u = http.get(f"{GITHUB_API}/users/{m['login']}", headers=h)
        if u.status_code != 200:
            continue
        data = u.json()
        email = (data.get("email") or "").strip()
        if email and _ADDR.fullmatch(email):
            name = data.get("name") or m["login"]
            url = data.get("html_url") or f"https://github.com/{m['login']}"
            out.append(Seen(email, "github", url,
                            f"{name} (public GitHub profile email: {email})"))  # fmt: skip
    return out


def propose(session: Session, cfg: Config, company_id: str, settings: dict[str, Any],
            http: httpx.Client | None = None,
            extra: list[Seen] | None = None) -> dict[str, list[str]]:  # fmt: skip
    """Add auto contacts for one company. Returns {"added", "named", "skipped"}. `extra` is
    what contact_sources.py saw elsewhere; the same rules apply to it."""
    out: dict[str, list[str]] = {"added": [], "named": [], "skipped": []}
    c = session.get(Company, company_id)
    meta = session.get(DiscoveredCompany, company_id)
    if c is None:
        return out
    cs = settings.get("contacts", {})
    website = (meta.website if meta else None) or c.careers_url
    domain = company_domain(website)
    seen = collect(session, company_id, settings) + (extra or [])
    if http is not None and cs.get("github_org_members", True):
        for org in github_orgs(session, company_id):
            seen += github_seen(cfg, http, org)
    yc_text = "\n".join(session.scalars(select(CompanyPage.text).where(
        CompanyPage.company_id == company_id,
        CompanyPage.url.like("%ycombinator.com/companies/%"))))  # fmt: skip
    fnames = founders(yc_text)
    info = json.loads(meta.links_json or "{}") if meta else {}
    fnames += [(f["name"], f.get("title") or "Founder") for f in info.get("founders", [])
               if f["name"].split() and f["name"] not in [n for n, _ in fnames]]  # fmt: skip
    press = {x.lower() for x in cs.get("press_fallback_locals", [])}
    good: dict[str, Seen] = {}
    press_only: dict[str, Seen] = {}
    for s in seen:
        e = s.email.lower()
        local = e.split("@", 1)[0].split("+", 1)[0]  # support+yc@ is support@
        if "noreply" in e:
            continue
        if not on_domain(e, domain) and not (s.founder and not is_excluded(local, settings)):
            out["skipped"].append(f"{e}: not on {domain or 'the company domain'}")
        elif local in press:
            press_only.setdefault(e, s)
        elif is_excluded(local, settings):
            out["skipped"].append(f"{e}: excluded ({local}@)")
        else:
            good.setdefault(e, s)
    if not good and press_only:
        for e, s in press_only.items():
            if s.general_contact:
                good[e] = s
    elif press_only:
        out["skipped"] += [f"{e}: press@ (other addresses exist)" for e in press_only]
    for e, s in good.items():
        if session.scalar(select(Contact.id).where(Contact.email == e)):
            continue
        local = e.split("@", 1)[0]
        match = next((n for n, _ in fnames if n.split()[0].lower() == local.split(".")[0]), None)
        is_press = e in press_only
        match = s.founder or match
        if match:
            name, greet, pri = match, match.split()[0], priority(local, settings, True)
            role = next((r for n, r in fnames if n == match), "Founder")
        else:
            name, greet, role = f"{c.name} ({local}@)", f"{c.name} team", None
            pri = int(cs.get("priority", {}).get("press_fallback", 90)) if is_press else \
                priority(local, settings, False)  # fmt: skip
        note = f"founder; published by them at {s.url}" if s.founder else \
            "founder (YC page)" if match else \
            ("press@ fallback: only address" if is_press else None)  # fmt: skip

        row = Contact(name=name, email=e, role=role, company_id=c.id, company_name=c.name,
                      greet_as=greet, source=f"auto: {s.kind}", source_url=s.url,
                      found_on=utcnow().strftime("%Y-%m-%d"), status="active", origin="auto",
                      priority=pri, relevance_note=note)  # fmt: skip
        session.add(row)
        session.flush()
        session.add(ContactEvidence(contact_id=row.id, source_kind=s.kind, url=s.url,
                                    quote=s.quote, page_id=s.page_id, hn_post_id=s.hn_post_id,
                                    fetched_at=utcnow()))  # fmt: skip
        session.flush()
        if why := low_reason(session, row, settings):
            row.priority = max(pri, int(cs.get("off_topic_priority", 95)))
            row.relevance_note = "; ".join(x for x in (note, f"low priority: {why}") if x)
        else:
            greet_named_person(session, row, settings)
            greet_founders(session, row, settings)
        audit.record(session, actor="system", action="contact_auto_add", entity_type="contact",
                     entity_id=str(row.id), after="active",
                     details={"company": c.id, "kind": s.kind, "url": s.url})  # fmt: skip
        out["added"].append(e)
    # Founders with no address: kept as proposed names (never sendable without an address).
    have = {n.lower() for n in session.scalars(select(Contact.name).where(
        Contact.company_id == c.id))}  # fmt: skip
    yc_url = next(iter(session.scalars(select(CompanyPage.url).where(
        CompanyPage.company_id == company_id,
        CompanyPage.url.like("%ycombinator.com/companies/%")))), None)  # fmt: skip
    for name, role in fnames:
        if name.lower() in have or yc_url is None:
            continue
        row = Contact(name=name, email=None, role=role, company_id=c.id, company_name=c.name,
                      greet_as=name.split()[0], source="auto: yc_page", source_url=yc_url,
                      found_on=utcnow().strftime("%Y-%m-%d"), status="proposed", origin="auto",
                      priority=priority("", settings, True),
                      relevance_note="founder (YC page); no address found")  # fmt: skip
        session.add(row)
        session.flush()
        i = yc_text.find(name)
        session.add(ContactEvidence(contact_id=row.id, source_kind="yc_page", url=yc_url,
                                    quote=quote_around(yc_text, i, i + len(name), 40),
                                    fetched_at=utcnow()))  # fmt: skip
        out["named"].append(name)
    return out


def propose_due(session: Session, cfg: Config, settings: dict[str, Any], http: httpx.Client | None,
                *, only: list[str] | None = None, limit: int | None = None,
                retry_days: int = 30) -> dict[str, Any]:  # fmt: skip
    """Run `propose` for discovered companies not looked at in `retry_days` (or `only`)."""
    from datetime import timedelta

    from ia.core.models import DiscoveryFetch
    from ia.discovery import fit

    since = utcnow() - timedelta(days=retry_days)
    recent = set(session.scalars(select(DiscoveryFetch.key).where(
        DiscoveryFetch.source == "contacts", DiscoveryFetch.fetched_at >= since)))  # fmt: skip
    ids = only or [i for i in session.scalars(select(DiscoveredCompany.company_id).order_by(
        DiscoveredCompany.first_seen_at, DiscoveredCompany.company_id)) if i not in recent]
    if not only:
        # Without pages there is nothing to look at, so such a company must not use up the limit.
        pages = set(session.scalars(select(CompanyPage.company_id).distinct()))
        pos = fit.reading_order(session)
        ids = sorted((i for i in ids if i in pages), key=lambda i: pos[i])
    out: dict[str, Any] = {"companies": 0, "added": [], "named": 0, "skipped": 0}
    for cid in ids[:limit] if limit is not None else ids:
        if session.scalar(select(CompanyPage.id).where(CompanyPage.company_id == cid)) is None:
            continue  # no pages yet: try again after enrichment
        r = propose(session, cfg, cid, settings, http)
        session.add(DiscoveryFetch(source="contacts", key=cid, status="ok",
                                   item_count=len(r["added"])))  # fmt: skip
        out["companies"] += 1
        out["added"] += [f"{cid}: {e}" for e in r["added"]]
        out["named"] += len(r["named"])
        out["skipped"] += len(r["skipped"])
        session.commit()  # contacts and marker together; the next company may ask GitHub
    return out