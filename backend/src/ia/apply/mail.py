"""What an email about an application says, and which application it belongs to. Rules only.

Privacy: a message is opened only when its sender is an application system, or its sender or
subject names a company we have a job at. The body is read in memory; only the kind and the words
that decided it are stored. Nothing goes to an AI.

Kinds: acknowledgement, rejection, interview, assessment, resume_request, info_request, positive,
out_of_office, bounce, ambiguous. Two rules keep a wrong guess cheap:
  - conditional sentences ("if you are selected we will schedule an interview") are ignored;
  - an email that fits two outcomes, or two jobs, is left for the owner (`ambiguous`, or an event
    without an application).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import states
from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.models import (
    Application,
    ApplicationEvent,
    Company,
    Contact,
    DiscoveredCompany,
    EmailEvent,
    Opportunity,
    Outreach,
    utcnow,
)
from ia.discovery.contacts_auto import company_domain
from ia.opportunities import sources
from ia.opportunities.web import html_to_text
from ia.outreach import sync
from ia.outreach.queue import as_utc
from ia.outreach.send import GmailLike, owner_address

# Senders that write for many employers: the company is named in the text, not in the address.
ATS_SENDERS = re.compile(
    r"@([\w-]+\.)*(greenhouse-mail\.io|greenhouse\.io|lever\.co|ashbyhq\.com|myworkday\.com|"
    r"myworkdayjobs\.com|icims\.com|smartrecruiters\.com|successfactors\.(com|eu)|"
    r"oraclecloud\.com|workablemail\.com|workable\.com|hackerrankforwork\.com|codesignal\.com|"
    r"amazon\.jobs|jobvite\.com|recruitee\.com|bamboohr\.com|teamtailor-mail\.com)$",
    re.I)  # fmt: skip
QUERY = (
    "-from:me -in:spam newer_than:{days}d (from:(greenhouse-mail.io OR greenhouse.io OR lever.co "
    "OR ashbyhq.com OR myworkday.com OR icims.com OR smartrecruiters.com OR successfactors.com "
    "OR oraclecloud.com OR workablemail.com OR workable.com OR hackerrankforwork.com OR "
    "codesignal.com OR amazon.jobs OR jobvite.com OR recruitee.com OR bamboohr.com OR "
    "teamtailor-mail.com) OR subject:(application OR applying OR applied OR interview OR "
    "assessment OR internship OR intern OR candidacy))")

_CONDITIONAL = re.compile(
    r"\b(if (you|your|we|there|selected|shortlisted|a )|should (you|your|we)\b|in case|"
    r"in the event|whether or not|unless|once we|only (candidates|those|applicants))",
    re.I)  # fmt: skip
_QUOTED = re.compile(r"^(On .{5,200} wrote:|-{2,} ?Original Message ?-{2,}|From: .+)\s*$", re.M)

_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("rejection", re.compile(
        r"(not|n't) (to )?(be )?(mov(e|ing)|proceed(ing)?|progress(ing)?|advanc(e|ing)|"
        r"continu(e|ing)) (you |your |forward|with|further|to the next)[^.\n]{0,60}|"
        r"(move|moving|proceed|proceeding|go|going) (forward|ahead) with (other|another)"
        r"[^.\n]{0,40}|"
        r"(position|role|opening|vacancy) (has been|is|was) (already |now )?(filled|closed|cancel)"
        r"\w*|(were|was|have|has) not (been )?(selected|shortlisted)|"
        r"unable to (offer you|move forward|proceed)|"
        r"(pursue|selected|chosen|decided on) other (candidates|applicants)|"
        r"no longer (being considered|under consideration)|unsuccessful (on this occasion|at this)",
        re.I)),
    ("interview", re.compile(
        r"(invite|inviting|like|love|want|pleased|happy|excited) [^.\n]{0,60}\binterview\b|"
        r"\binterview (invitation|invite|request|confirmation|scheduled|has been scheduled)|"
        r"(schedule|book|arrange|set up|pick a time for) (an?|your|the)?[^.\n]{0,30}"
        r"\b(interview|phone screen|screening call)\b|"
        r"\bnext (step|stage|round)\b[^.\n]{0,60}\binterview\b", re.I)),
    ("assessment", re.compile(
        r"\b(online|coding|technical|hackerrank|codesignal) (assessment|challenge|test|exercise)\b|"
        r"\btake-?home (assignment|test|exercise)\b|"
        r"\b(complete|start|take) (the|your|our|an?) [^.\n]{0,30}\b(assessment|challenge|test)\b",
        re.I)),
    ("resume_request", re.compile(
        r"\b(send|share|forward|attach|provide|email)\b[^.\n]{0,40}\b(resume|résumé|cv)\b", re.I)),
    ("info_request", re.compile(
        r"\b(could|can|would) you (please |kindly )?(provide|confirm|share|send|tell|let|clarify|"
        r"complete|update)\b[^.\n]{0,60}|\bplease (provide|confirm|clarify|complete|update|reply "
        r"with|let us know)\b[^.\n]{0,60}|\b(additional|more|further|missing) information "
        r"(is |about |from )?(required|needed|you|regarding)", re.I)),
    ("positive", re.compile(
        r"\b(would|'d) (love|like|be happy|be glad) to (chat|talk|connect|speak|meet|hear more|"
        r"learn more)\b|\b(happy|glad|keen) to (chat|talk|connect|speak|meet)\b|"
        r"\blet'?s (chat|talk|connect|set up|find a time|schedule)\b|"
        r"\bare you (free|available)\b[^.\n]{0,50}|\bwhen (are|would) you (be )?(free|available)|"
        r"\b(impressive|impressed)\b[^.\n]{0,40}", re.I)),
    ("acknowledgement", re.compile(
        r"\bthank(s| you)[^.\n]{0,20} for (applying|your application|submitting|your interest)|"
        r"\b(received|got) your (job )?application\b|"
        r"\bapplication (has been |was |is )?(successfully )?(received|submitted|complete)\b|"
        r"\byou(r| have|'ve) (successfully )?applied\b", re.I)),
]  # fmt: skip
OUTCOMES = ("rejection", "interview")


def body_text(raw: bytes) -> str:
    """The new part of a message as plain text: quoted earlier messages are cut off."""
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except (LookupError, UnicodeError):  # unknown charset
        return ""
    if part.get_content_type() == "text/html":
        text = html_to_text(text)[0]
    text = text.replace("\r\n", "\n").replace("’", "'")
    if m := _QUOTED.search(text):
        text = text[: m.start()]
    text = "\n".join(ln for ln in text.split("\n") if not ln.lstrip().startswith(">"))
    # A paragraph wrapped at 72 columns is one line for the rules.
    return re.sub(r"(?<!\n)\n(?!\n|\s*[-*•])", " ", text)


def classify(subject: str, body: str) -> tuple[str, str]:
    """(kind, the words that decided it)."""
    sentences = re.split(r"(?<=[.!?])\s+|\n+", f"{subject}\n{body}")
    text = "\n".join(s for s in sentences if not _CONDITIONAL.search(s))
    hits = {}
    for kind, pattern in _RULES:
        if m := pattern.search(text):
            hits[kind] = " ".join(m.group(0).split())[:160]
    both = [k for k in OUTCOMES if k in hits]
    if len(both) == 2:
        return "ambiguous", "; ".join(f"{k}: {hits[k]}" for k in both)
    for kind, _ in _RULES:  # the list's order: an outcome beats "thank you for applying"
        if kind in hits:
            return kind, hits[kind]
    return "ambiguous", "no known wording"


# ---------------------------------------------------------------------------- linking


def _word(name: str) -> re.Pattern[str]:
    """Case-sensitive: "Scale" is a company, "at scale" is not."""
    return re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")


@dataclass
class Job:
    id: int
    company: str
    title: str
    domain: str | None
    status: str | None  # of its application


def jobs(session: Session) -> list[Job]:
    apps = dict(session.execute(select(Application.opportunity_id, Application.status)).all())
    sites = dict(session.execute(select(DiscoveredCompany.company_id,
                                        DiscoveredCompany.website)).all())  # fmt: skip
    careers = dict(session.execute(select(Company.id, Company.careers_url)).all())
    out = []
    for o in session.scalars(select(Opportunity).order_by(Opportunity.id)):
        site = sites.get(o.company_id or "") or careers.get(o.company_id or "")
        domain = company_domain(site)
        if domain and sources.portal_kind(f"https://{domain}") != "other":
            domain = None  # a board's address says nothing about the company's own
        out.append(Job(o.id, o.company_name, o.title, domain, apps.get(o.id)))
    return out


def _of_company(found: list[Job], frm: str, subject: str, text: str) -> list[Job]:
    name, addr = parseaddr(frm)
    host = addr.rsplit("@", 1)[-1].lower()
    own = [j for j in found if j.domain and (host == j.domain or host.endswith("." + j.domain))]
    if own:
        return own
    for where in (name, subject, text):
        named = [j for j in found if _word(j.company).search(where)]
        if named:  # "Amazon Web Services" is not "Amazon"
            longest = max(len(j.company) for j in named)
            return [j for j in named if len(j.company) == longest]
    return []


def link(found: list[Job], frm: str, subject: str, text: str) -> tuple[Job | None, str]:
    """(job, how), or (None, why it is left for the owner). Never a guess between two jobs."""
    same = _of_company(found, frm, subject, text)
    if not same:
        return None, "no known company"
    if len({j.company.lower() for j in same}) > 1:
        return None, "names several companies"
    said = " ".join(f"{subject}\n{text}".lower().split())
    titled = [j for j in same if " ".join(j.title.lower().split()) in said]
    if titled:
        longest = max(len(j.title) for j in titled)
        titled = [j for j in titled if len(j.title) == longest]
        if len(titled) == 1:
            return titled[0], "company and job title"
        same = titled
    active = [j for j in same if j.status not in (None, "SKIPPED", "EXPIRED", "WITHDRAWN")]
    if len(active) == 1:
        return active[0], "the only application at this company"
    if not active and len(same) == 1:
        return same[0], "the only job at this company"
    return None, f"{len(active) or len(same)} jobs at {same[0].company}, title not named"


# ------------------------------------------------------------------------ status changes


def for_job(session: Session, opp_id: int, variant: str | None = None) -> Application:
    """The job's application row, created if there is none (applied outside the tool)."""
    app = session.scalar(select(Application).where(Application.opportunity_id == opp_id))
    if app is None:
        opp = session.get(Opportunity, opp_id)
        assert opp is not None
        app = Application(opportunity_id=opp_id, status="PREPARING", portal_url=opp.url,
                          portal_kind=sources.portal_kind(opp.url), variant_id=variant,
                          notes_json="[]")  # fmt: skip
        session.add(app)
        session.flush()
    return app


def submitted(session: Session, app: Application, at: datetime, *, actor: str,
              reason: str) -> None:  # fmt: skip
    if app.status in ("SKIPPED", "EXPIRED"):
        states.transition(session, "application", app, str(app.id), "PREPARING", actor=actor,
                          details={"reason": reason})  # fmt: skip
    states.transition(session, "application", app, str(app.id), "SUBMITTED", actor=actor,
                      details={"reason": reason})  # fmt: skip
    app.submitted_at, app.updated_at = app.submitted_at or at, utcnow()


def apply_kind(session: Session, app: Application, kind: str, at: datetime,
               reason: str) -> None:  # fmt: skip
    """The status an email proves. Anything else is only recorded as an event."""
    target = {"acknowledgement": "SUBMITTED", "interview": "INTERVIEW",
              "assessment": "SUBMITTED", "rejection": "REJECTED"}.get(kind)  # fmt: skip
    if target is None or app.status == target:
        return
    if app.status in ("PREPARING", "READY", "APPROVED", "SKIPPED", "EXPIRED"):
        submitted(session, app, at, actor="system", reason=reason)
    if target != "SUBMITTED" and target in states.APPLICATION[app.status]:
        states.transition(session, "application", app, str(app.id), target, actor="system",
                          details={"reason": reason})  # fmt: skip
        app.updated_at = utcnow()


def assign(session: Session, event_id: int, opp_id: int) -> Application:
    """The owner says which job an unlinked email is about."""
    ev = session.get(ApplicationEvent, event_id)
    if ev is None or ev.application_id is not None:
        raise ValueError(f"no unlinked email {event_id}")
    if session.get(Opportunity, opp_id) is None:
        raise ValueError(f"no opportunity {opp_id}")
    app = for_job(session, opp_id)
    ev.application_id = app.id
    if _newest(session, app, ev):
        apply_kind(session, app, ev.kind, ev.at, f"email {ev.id}, linked by the owner")
    return app


def _newest(session: Session, app: Application, ev: ApplicationEvent) -> bool:
    """An older email than one already applied must not undo it."""
    later = session.scalars(select(ApplicationEvent).where(
        ApplicationEvent.application_id == app.id, ApplicationEvent.id != ev.id,
        ApplicationEvent.kind.in_(("rejection", "interview", "assessment"))))  # fmt: skip
    return all(as_utc(x.at) <= as_utc(ev.at) for x in later)


# --------------------------------------------------------------------------------- scan


@dataclass
class MailReport:
    kinds: Counter = field(default_factory=Counter)
    linked: list[str] = field(default_factory=list)
    unlinked: int = 0
    replies: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def scan(cfg: Config, gm: GmailLike, *, days: int = 30) -> MailReport:
    """Application emails of the last `days`, each handled once, oldest first."""
    rep = MailReport()
    me = owner_address(cfg).lower()
    with session_scope(cfg) as s:
        found = jobs(s)
        known = set(s.scalars(select(ApplicationEvent.gmail_message_id)))
        known |= set(s.scalars(select(EmailEvent.gmail_message_id)))
        contacts = {(e or "").lower() for e in s.scalars(select(Contact.email))}
    metas = []
    # shortcut: the newest 100 matches per run; page through the list if a run ever finds more.
    for mid in gm.list_messages(QUERY.format(days=days), 100):
        if mid in known:
            continue
        try:
            metas.append(gm.get_message_meta(mid))
        except Exception as e:  # one bad message must not stop the scan
            rep.errors.append(f"{mid}: {e}")
    for m in sorted(metas, key=lambda x: x["internal_ms"]):
        h = m["headers"]
        frm, subject = h.get("from", ""), h.get("subject", "")
        addr = parseaddr(frm)[1].lower()
        if addr == me or "x-ia-approval" in h or addr in contacts:
            continue  # our own mail; replies to outreach are handled by `ia sync`
        # Only the employer or its application system can move an application. Anyone else
        # naming a company (a job alert, a friend) at most leaves an email for the owner.
        trusted = bool(ATS_SENDERS.search(addr) or _of_company(found, frm, "", ""))
        if not trusted and not _of_company(found, "", subject, ""):
            continue  # someone else's mail: never opened
        try:
            text = body_text(gm.get_message_raw(m["id"]))
        except Exception as e:
            rep.errors.append(f"{m['id']}: {e}")
            continue
        if sync._from_daemon(m):
            kind, why = "bounce", "delivery failure"
        elif h.get("auto-submitted", "").lower() == "auto-replied" or re.match(
                r"(automatic reply|out of office)", subject, re.I):  # fmt: skip
            kind, why = "out_of_office", subject[:160]
        else:
            kind, why = classify(subject, text)
        job, how = link(found, frm, subject, text)
        if job is None and kind == "ambiguous":
            continue  # nothing recognised: newsletters and job alerts
        at = datetime.fromtimestamp(m["internal_ms"] / 1000, UTC)
        with session_scope(cfg) as s:
            ev = ApplicationEvent(kind=kind, gmail_message_id=m["id"],
                                  gmail_thread_id=m["thread_id"], sender=frm, subject=subject,
                                  reason=f"{why} [{how}]", at=at)  # fmt: skip
            s.add(ev)
            s.flush()
            rep.kinds[kind] += 1
            if job is None or not trusted or (job.status is None and kind not in (
                    "acknowledgement", "rejection", "interview", "assessment")):  # fmt: skip
                rep.unlinked += 1
                continue
            app = for_job(s, job.id)
            ev.application_id = app.id
            if _newest(s, app, ev):
                apply_kind(s, app, kind, at, f"email {m['id']}: {kind}")
            job.status = app.status
            rep.linked.append(f"{job.company}, {job.title}: {kind}")
    classify_replies(cfg, gm, rep)
    return rep


def classify_replies(cfg: Config, gm: GmailLike, rep: MailReport) -> None:
    """Say what each reply to our own outreach is. The owner's own tag is never changed."""
    with session_scope(cfg) as s:
        todo = [(e.id, e.gmail_message_id) for e in s.scalars(select(EmailEvent).where(
            EmailEvent.kind == "reply", EmailEvent.gmail_message_id.is_not(None)))
            if "class" not in json.loads(e.details_json or "{}")]  # fmt: skip
    for event_id, mid in todo:
        try:
            raw = gm.get_message_raw(mid)  # type: ignore[arg-type]
        except Exception as e:
            rep.errors.append(f"reply {mid}: {e}")
            continue
        msg = BytesParser(policy=policy.default).parsebytes(raw, headersonly=True)
        kind, why = classify(str(msg.get("Subject", "")), body_text(raw))
        with session_scope(cfg) as s:
            e = s.get(EmailEvent, event_id)
            assert e is not None
            e.details_json = json.dumps({**json.loads(e.details_json or "{}"),
                                         "class": kind, "why": why})  # fmt: skip
            o = s.get(Outreach, e.outreach_id)
            assert o is not None
            rep.replies.append(f"{o.company_name}: {kind}")
            if o.opportunity_id and kind in ("interview", "rejection", "assessment"):
                app = s.scalar(select(Application).where(
                    Application.opportunity_id == o.opportunity_id))  # fmt: skip
                if app is not None and app.status in ("SUBMITTED", "INTERVIEW"):
                    apply_kind(s, app, kind, as_utc(e.at), f"reply {mid}: {kind}")
