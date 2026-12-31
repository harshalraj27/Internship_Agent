"""Internships named in job-alert emails from LinkedIn, Wellfound, Internshala and Unstop
(decision 040). The sites themselves are never opened: only the email is read.

Privacy: only mail from the addresses in `SITES` is opened. The body is read in memory; what is
stored is each job's title, company, place and link. Nothing goes to an AI.

A card starts at the first link to a job and ends at the first link to another one. Its title is
the first real line, the company the next. A job whose company cannot be read is not guessed: it
is counted, and an email with no readable job is named in the report.

shortcut: the layouts were written without a real alert email at hand; check the first ones with
`ia alerts` and adjust `_NOISE` or `SITES` if it names emails it could not read.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from html.parser import HTMLParser
from urllib.parse import unquote

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ia.core import states
from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.models import Application, Opportunity, OpportunitySource, utcnow
from ia.discovery import registry
from ia.opportunities import boards, roles, scoring, scout
from ia.outreach.queue import as_utc
from ia.outreach.send import GmailLike

SOURCE = "mail-"  # + site; the column holds 16 characters
STALE = timedelta(days=30)  # a NEW job no alert has named for this long is closed

# site -> (senders, a job's link with its id as `id`, the link that is stored)
SITES: dict[str, tuple[tuple[str, ...], re.Pattern[str], str]] = {
    "linkedin": (
        ("jobalerts-noreply@linkedin.com", "jobs-listings@linkedin.com"),
        re.compile(r"linkedin\.com/(?:comm/)?jobs/view/(?:[^/?#\s]*-)?(?P<id>\d{6,})"),
        "https://www.linkedin.com/jobs/view/{id}"),
    "wellfound": (
        ("@wellfound.com", "@angel.co"),
        re.compile(r"wellfound\.com/(?:[^\s\"'<>#]*[?&]job_listing_id=|jobs/)(?P<id>\d{4,})"),
        "https://wellfound.com/jobs/{id}"),
    "internshala": (
        ("@internshala.com",),
        re.compile(r"internshala\.com/(?P<id>(?:internship|job)/detail/[\w-]+)"),
        "https://internshala.com/{id}"),
    "unstop": (
        ("@unstop.com", "@unstop.news"),
        re.compile(r"unstop\.com/(?P<id>(?:internships|jobs)/[\w-]+-\d+)"),
        "https://unstop.com/{id}"),
}  # fmt: skip
QUERY = "-in:spam newer_than:{days}d from:({senders})"

# Lines of a card that are not its title, company or place.
_NOISE = re.compile(
    r"^(?:(?:view|see|apply|easy apply|quick apply|actively|be an early|promoted|save job|"
    r"new (?:jobs?|internships?|match(?:es)?)|hiring (?:multiple|now|fast|urgently)|posted|stipend|"
    r"duration|start date|deadline|school alum|connections?|"
    r"fast growing|your job alert|jobs? (?:for|similar)|recommended|top match)\b.*|"
    r"(?:new|hiring|save|logo|image)|[₹$€£].*|\d[\d,.+\s–-]*(?:applicants?|minutes?|hours?|days?|weeks?|months?|school|alumni|"
    r"connections?|employees|k\b).*|[\d.,/]+|\W*)$", re.I)  # fmt: skip
_INLINE = ("b", "strong", "i", "em", "mark")
_HOME = re.compile(r"\bwork from home\b|\bwfh\b", re.I)


@dataclass
class Job:
    site: str
    external_id: str
    url: str
    title: str
    company: str
    location: str


class _Tokens(HTMLParser):
    """The email as a list of ("link", href) and ("text", line)."""

    def __init__(self) -> None:
        super().__init__()
        self.out: list[tuple[str, str]] = []
        self.skip = 0
        self.inline = False  # only bold or italics since the last text: the same line goes on

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.skip += tag in ("style", "script", "title")
        self.inline = tag in _INLINE
        if tag == "a":
            self.out.append(("link", dict(attrs).get("href") or ""))

    def handle_endtag(self, tag: str) -> None:
        self.skip -= tag in ("style", "script", "title") and self.skip > 0
        self.inline = tag in _INLINE

    def handle_data(self, data: str) -> None:
        if not self.skip and (line := " ".join(data.split())):
            if self.inline and self.out and self.out[-1][0] == "text":
                line = f"{self.out.pop()[1]} {line}"
            self.out.append(("text", line))


def site_of(sender: str) -> str | None:
    addr = parseaddr(sender)[1].lower()
    return next((k for k, (senders, _, _) in SITES.items() for s in senders
                 if addr == s or s.startswith("@") and (
                     addr.endswith(s) or addr.endswith("." + s[1:]))), None)  # fmt: skip


def _tokens(raw: bytes) -> list[tuple[str, str]]:
    part = BytesParser(policy=policy.default).parsebytes(raw).get_body(("html", "plain"))
    if part is None:
        return []
    try:
        text = part.get_content()
    except (LookupError, UnicodeError):  # unknown charset
        return []
    if part.get_content_type() == "text/html":
        t = _Tokens()
        t.feed(text)
        return t.out
    out: list[tuple[str, str]] = []  # plain text names a job first and gives its link below
    paras: list[list[str]] = [[]]
    for line in map(str.strip, text.splitlines()):
        if links := re.findall(r"https?://\S+", line):
            paras = [x for x in paras if x]
            # the paragraph above the link, or all of them when it is a single line
            card = paras[-1] if paras and len(paras[-1]) > 1 else sum(paras, [])
            out += [*(("link", u) for u in links), *(("text", x) for x in card)]
            paras = [[]]
        elif not line:
            paras.append([])
        elif re.fullmatch(r"\W*", line):  # a ruler between jobs
            paras = [[]]
        else:
            paras[-1].append(" ".join(line.split()))
    return out


def _slug(external_id: str) -> tuple[str, str, str]:
    """(title, place, company) an Internshala link spells out."""
    m = re.fullmatch(r"internship/detail/(.+?)-internship(?:-in-(.+?))?-at-(.+?)-?\d*", external_id)
    if not m:
        return "", "", ""
    title, place, company = (" ".join((x or "").split("-")) for x in m.groups())
    if title.startswith("work from home "):
        title, place = title.removeprefix("work from home "), "remote"
    return title.title(), place.title(), company.title()


def read(raw: bytes, site: str) -> tuple[list[Job], int]:
    """(the jobs of one alert email, how many more had no readable title or company)."""
    _, pattern, link = SITES[site]
    cards: dict[str, list[str]] = {}
    current: str | None = None
    for kind, value in _tokens(raw):
        if kind == "text":
            if current is not None:
                cards[current].append(value)
            continue
        # a tracking link often carries the real address, encoded once or twice
        m = pattern.search(unquote(unquote(value)))
        if m:
            current = m["id"]
            cards.setdefault(current, [])
    jobs, unread = [], 0
    for ext, lines in cards.items():
        title, place, company = _slug(ext) if site == "internshala" else ("", "", "")
        real = list(dict.fromkeys(x for x in lines if not _NOISE.match(x)))  # some repeat it
        home = any(_HOME.search(x) for x in lines)
        if real:
            title = real[0]
            rest = [p.strip() for x in real[1:4] for p in re.split(r"\s+[·•|]\s+", x) if p.strip()]
            company = rest[0].removeprefix("at ") if rest else company
            place = rest[1] if len(rest) > 1 else place
        if not title or not company or roles.is_india(company) or (
                roles.is_remote_unspecified(company) or roles.is_intern(company)):  # fmt: skip
            unread += 1
            continue
        if ext.startswith(("internship/", "internships/")) and not roles.is_intern(title):
            title += " Internship"  # the link says so, the title does not
        jobs.append(Job(site, ext[-200:], link.format(id=ext), title[:200], company[:200],
                        "Remote" if home else place[:200]))  # fmt: skip
    return jobs, unread


@dataclass
class Report:
    emails: int = 0
    jobs: Counter = field(default_factory=Counter)  # upsert's answer -> number
    skipped: Counter = field(default_factory=Counter)
    unreadable: list[str] = field(default_factory=list)  # emails with no job I could read
    closed: int = 0
    errors: list[str] = field(default_factory=list)


def scan(cfg: Config, gm: GmailLike, *, days: int = 7) -> Report:
    """Store the internships of the last `days` of alert emails. Reading one twice is harmless:
    a job is keyed by its site and id."""
    rep = Report()
    senders = " OR ".join(s.removeprefix("@") for v, _, _ in SITES.values() for s in v)
    found: list[Job] = []
    for mid in gm.list_messages(QUERY.format(days=days, senders=senders), 100):
        try:
            head = gm.get_message_meta(mid)["headers"]
            site = site_of(head.get("from", ""))
            if site is None:
                continue
            jobs, unread = read(gm.get_message_raw(mid), site)
        except Exception as e:  # one bad message must not stop the scan
            rep.errors.append(f"{mid}: {e}")
            continue
        rep.emails += 1
        rep.skipped["company not readable"] += unread
        if not jobs:
            rep.unreadable.append(f"{site}: {head.get('subject', '')[:80]}")
        found += jobs
    with session_scope(cfg) as s:
        prof = scoring.load_profile(s, cfg, implied=True)
        settings = scoring.load_settings(cfg)
        for j in found:
            why = scout.prefilter(boards.Posting(SOURCE + j.site, j.external_id, j.title,
                                                 j.location, j.url))  # fmt: skip
            if why:
                rep.skipped[why] += 1
                continue
            if _listed(s, j):  # the company's own posting says more, and when it closes
                rep.skipped["already found on the company's own board"] += 1
                continue
            u = scout.upsert(s, cfg, source=SOURCE + j.site, external_id=j.external_id,
                             company_id=registry.existing_id(s, j.company), company_name=j.company,
                             title=j.title, location=j.location, url=j.url, text="")  # fmt: skip
            rep.jobs[u.how] += 1
            if u.how == "new":
                scout.process(s, cfg, u.opp, prof, settings)  # no description: rules only
        rep.closed = close_stale(s)
    return rep


def _listed(session: Session, j: Job) -> bool:
    """Is this job stored from another source? Its place is often written differently there, so
    only "in India or not" is compared."""
    return any(scout._norm(o.title) == scout._norm(j.title)
               and roles.is_india(o.location) == roles.is_india(j.location)
               and _on_a_board(session, o)
               for o in session.scalars(select(Opportunity).where(
                   func.lower(Opportunity.company_name) == j.company.lower())))  # fmt: skip


def _on_a_board(session: Session, o: Opportunity) -> bool:
    return any(not k.startswith(SOURCE) for k in session.scalars(
        select(OpportunitySource.source).where(OpportunitySource.opportunity_id == o.id)))


def close_stale(session: Session) -> int:
    """No board tells when these jobs end, so an untouched one closes when alerts stop naming it."""
    n = 0
    for o in session.scalars(select(Opportunity).where(
            Opportunity.status == "NEW",
            Opportunity.id.not_in(select(Application.opportunity_id)))):  # fmt: skip
        if as_utc(o.last_seen_at) > utcnow() - STALE:
            continue
        found = session.scalar(select(OpportunitySource.id).where(
            OpportunitySource.opportunity_id == o.id).limit(1))  # fmt: skip
        if found and not _on_a_board(session, o):
            states.transition(session, "opportunity", o, str(o.id), "CLOSED", actor="system",
                              details={"reason": "no alert has named it for 30 days"})  # fmt: skip
            n += 1
    return n
