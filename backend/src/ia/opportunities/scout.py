"""`ia scout` and `ia add`: boards/manual -> opportunities -> extraction -> eligibility -> score.

Dedupe, in order (the first that matches wins):
  1. same (source, external_id)           the same posting seen again
  2. same canonical URL                   e.g. a manual add of a board posting
  3. same company | title | location      the same job listed twice
A matched posting gets a new opportunity_sources row, never a new opportunity.

No repeat AI calls: extraction is skipped when the stored jd_extraction has the same input
hash and prompt version and is not provisional. A provisional (rules) result is retried
through the router, which serves the free API if it is available, else the cached rules result.
When no free provider has budget left (core/ai/quota.py), the remaining JDs are "deferred":
no request, no rules fallback; the next run picks them up.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit, states
from ia.core.ai import cache, quota
from ia.core.ai.base import Backend, get_spec
from ia.core.ai.router import run_task
from ia.core.ai.schemas import JdExtractInput, JdExtractOutput
from ia.core.config import Config
from ia.core.hashing import normalize_text, sha256_hex
from ia.core.models import (
    Company,
    EligibilityResult,
    JdExtraction,
    MatchAssessment,
    Opportunity,
    OpportunitySource,
    utcnow,
)
from ia.opportunities import (
    boards,
    companies,
    dates,
    eligibility,
    pages,
    roles,
    scoring,
    sources,
    targets,
    web,
)

# Sites the tool must never automate (CLAUDE.md rule 8): paste the JD text instead.
BLOCKED_HOSTS = ("linkedin.com", "unstop.com", "internshala.com", "wellfound.com",
                 "claude.ai", "x.com", "twitter.com")


# ---------------------------------------------------------------------------- helpers


def canonical_url(url: str | None) -> str | None:
    """https, lower-case host, no fragment, no tracking params, no trailing slash."""
    if not url:
        return None
    p = urlsplit(url.strip())
    q = [
        (k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(("utm_", "ref", "source"))
    ]
    path = p.path.rstrip("/") or "/"
    return urlunsplit(("https", p.netloc.lower(), path, urlencode(sorted(q)), ""))


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", s.lower())).strip()


def dedupe_key(company: str, title: str, location: str) -> str:
    return sha256_hex(f"{_norm(company)}|{_norm(title)}|{_norm(location)}")


def prefilter(p: boards.Posting) -> str | None:
    """None if the posting becomes an opportunity, else why not. Intern + target family +
    (no year in the title, or 2027). Location is NOT filtered here: eligibility decides."""
    if not p.intern:
        return "not an internship"
    fam = p.family
    if not roles.is_target(fam):
        return f"role family {fam}"
    years = re.findall(r"\b20\d\d\b", p.title)
    if years and "2027" not in years:
        return f"year {'/'.join(years)}"
    return None


def blocked(url: str | None) -> str | None:
    """The site of this link, if the tool must never automate it."""
    host = (urlsplit(url or "").hostname or "").rstrip(".")  # "site.com." is the same site
    return next((h for h in BLOCKED_HOSTS if host == h or host.endswith("." + h)), None)


def store_jd(cfg: Config, text: str) -> tuple[str, str]:
    text = normalize_text(text).strip() + "\n"
    digest = sha256_hex(text)
    path = cfg.raw_dir / "jds" / f"{digest}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(text, encoding="utf-8", newline="\n")
    return str(path), digest


# ----------------------------------------------------------------------------- upsert


@dataclass
class Upsert:
    opp: Opportunity
    how: str  # new | same_source | same_url | same_key


def upsert(
    session: Session,
    cfg: Config,
    *,
    source: str,
    external_id: str,
    company_id: str | None,
    company_name: str,
    title: str,
    location: str,
    url: str | None,
    text: str,
    raw_path: str | None = None,
    posted_on: date | None = None,
    deadline: date | None = None,
) -> Upsert:
    """`text=""` means the description could not be read this time: a stored one is kept."""
    now = utcnow()
    jd_path, jd_hash = store_jd(cfg, text)
    curl = canonical_url(url)
    src = session.scalar(
        select(OpportunitySource).where(
            OpportunitySource.source == source, OpportunitySource.external_id == external_id
        )
    )
    if src is not None:
        opp = session.get(Opportunity, src.opportunity_id)
        assert opp is not None
        src.fetched_at, src.raw_path = now, raw_path or src.raw_path
        opp.title, opp.location, opp.url = title, location, url or opp.url
        opp.role_family = roles.classify(title)
        opp.last_seen_at = now
        if text.strip() and opp.jd_hash != jd_hash:
            if stored_text(opp):  # the first description of a listing is not a change
                opp.changed_at = now
                audit.record(session, actor="system", action="opportunity_change",
                             entity_type="opportunity", entity_id=str(opp.id),
                             before=opp.jd_hash, after=jd_hash)  # fmt: skip
            opp.jd_path, opp.jd_hash = jd_path, jd_hash
        _set_dates(opp, posted_on, deadline)
        if opp.status == "CLOSED":
            opp.reposted_at = now
            states.transition(session, "opportunity", opp, str(opp.id), "NEW",
                              actor="system", details={"reason": "seen again"})  # fmt: skip
        return Upsert(opp, "same_source")

    opp, how = None, "new"
    if curl:
        hit = session.scalar(select(OpportunitySource).where(OpportunitySource.url == curl))
        if hit is not None:
            opp, how = session.get(Opportunity, hit.opportunity_id), "same_url"
    key = dedupe_key(company_name, title, location)
    if opp is None:
        opp = session.scalar(select(Opportunity).where(Opportunity.dedupe_key == key))
        how = "same_key" if opp is not None else "new"
    if opp is None:
        opp = Opportunity(
            dedupe_key=key,
            company_id=company_id,
            company_name=company_name,
            title=title,
            location=location,
            url=url,
            role_family=roles.classify(title),
            jd_path=jd_path,
            jd_hash=jd_hash,
            status="NEW",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(opp)
        session.flush()
        audit.record(session, actor="system", action="opportunity_add",
                     entity_type="opportunity", entity_id=str(opp.id), after="NEW",
                     details={"source": source, "external_id": external_id})  # fmt: skip
    else:
        opp.last_seen_at = now
        if text.strip() and not stored_text(opp):
            opp.jd_path, opp.jd_hash = jd_path, jd_hash
        if opp.status == "CLOSED":
            opp.reposted_at = now
            states.transition(session, "opportunity", opp, str(opp.id), "NEW",
                              actor="system", details={"reason": f"seen via {source}"})  # fmt: skip
    _set_dates(opp, posted_on, deadline)
    session.add(
        OpportunitySource(
            opportunity_id=opp.id,
            source=source,
            external_id=external_id,
            url=curl,
            fetched_at=now,
            raw_path=raw_path,
        )
    )
    session.flush()
    return Upsert(opp, how)


def stored_text(opp: Opportunity) -> str:
    p = Path(opp.jd_path)
    return p.read_text(encoding="utf-8").strip() if p.exists() else ""


def _set_dates(opp: Opportunity, posted_on: date | None, deadline: date | None) -> None:
    """The source's own dates win; otherwise a deadline the description states."""
    opp.posted_on = posted_on or opp.posted_on
    if deadline:
        opp.deadline, opp.deadline_quote = deadline, None
    elif found := dates.deadline_in(stored_text(opp)):
        opp.deadline, opp.deadline_quote = found


def close_missing(session: Session, company_id: str, source: str, seen: set[str]) -> list[int]:
    """Opportunities whose board posting disappeared become CLOSED - unless the owner added
    them by hand too, or another board still lists them."""
    closed = []
    rows = session.execute(
        select(Opportunity, OpportunitySource)
        .join(OpportunitySource, OpportunitySource.opportunity_id == Opportunity.id)
        .where(Opportunity.company_id == company_id, OpportunitySource.source == source)
    ).all()
    for opp, src in rows:
        if src.external_id in seen or opp.status == "CLOSED":
            continue
        others = session.scalars(
            select(OpportunitySource).where(
                OpportunitySource.opportunity_id == opp.id, OpportunitySource.id != src.id
            )
        ).all()
        if any(o.source == "manual" or o.external_id in seen for o in others):
            continue
        states.transition(session, "opportunity", opp, str(opp.id), "CLOSED",
                          actor="system", details={"reason": f"not on {source} board"})  # fmt: skip
        closed.append(opp.id)
    return closed


# ---------------------------------------------------------------------------- process


@dataclass
class Processed:
    extraction: str  # reused | ok | provisional | cache_hit | pending | deferred | no_text
    verdict: str
    score: float


def _extract(
    session: Session,
    cfg: Config,
    opp: Opportunity,
    text: str,
    backends: tuple[Backend, ...] | None,
    client: httpx.Client | None,
) -> tuple[JdExtractOutput | None, str]:
    if len(text.strip()) < 20:
        return None, "no_text"
    spec = get_spec("jd_extract")
    inp = JdExtractInput(jd_text=text, title=opp.title, company=opp.company_name)
    ih = cache.input_hash(inp)
    row = session.get(JdExtraction, opp.id)
    fresh = row and row.input_hash == ih and row.prompt_version == spec.prompt_version
    if fresh and not row.provisional:
        return JdExtractOutput.model_validate_json(row.output_json), "reused"
    plan = backends or spec.backends
    if Backend.FREE_API in plan and quota.exhausted(session, cfg):
        # Every free provider is out of budget (cooling after a 429, or at its daily cap).
        # Leave this JD for the next run instead of sending requests or falling back to rules.
        if fresh:
            return JdExtractOutput.model_validate_json(row.output_json), "deferred"
        return None, "deferred"
    res = run_task(session, cfg, "jd_extract", inp, backends=backends, client=client)
    if res.output is None:
        if fresh:
            return JdExtractOutput.model_validate_json(row.output_json), "pending"
        return None, "pending"
    assert isinstance(res.output, JdExtractOutput)
    if row is None:
        row = JdExtraction(opportunity_id=opp.id)
        session.add(row)
    row.input_hash, row.prompt_version, row.backend = ih, spec.prompt_version, res.backend or ""
    row.provisional = res.status == "provisional"
    row.output_json, row.created_at = res.output.model_dump_json(), utcnow()
    status = "cache_hit" if res.cache_hit and res.status == "ok" else res.status
    return res.output, status


def process(
    session: Session,
    cfg: Config,
    opp: Opportunity,
    prof: scoring.Profile,
    settings: dict,
    *,
    backends: tuple[Backend, ...] | None = None,
    client: httpx.Client | None = None,
) -> Processed:
    text = Path(opp.jd_path).read_text(encoding="utf-8")
    ex, how = _extract(session, cfg, opp, text, backends, client)
    cand = settings["candidate"]
    el = eligibility.evaluate(
        title=opp.title,
        location=opp.location,
        jd_text=text,
        ex=ex,
        grad_year=int(cand["graduation_year"]),
        grad_month=int(cand.get("graduation_month", 6)),
        home_country=cand.get("home_country", "India"),
    )
    er = session.get(EligibilityResult, opp.id) or EligibilityResult(opportunity_id=opp.id)
    er.verdict, er.reasons_json = el.verdict, json.dumps(el.reasons_dicts())
    er.is_research, er.rules_version, er.computed_at = (
        el.is_research,
        eligibility.RULES_VERSION,
        utcnow(),
    )
    session.add(er)
    a = scoring.assess(ex=ex, title=opp.title, location=opp.location, jd_text=text,
                       family=opp.role_family, prof=prof, settings=settings)  # fmt: skip
    ma = session.get(MatchAssessment, opp.id) or MatchAssessment(opportunity_id=opp.id)
    ma.score, ma.dims_json = a.score, json.dumps(a.dims)
    ma.matched_json, ma.missing_json = json.dumps(a.matched), json.dumps(a.missing)
    ma.top_claims_json, ma.variant_id = json.dumps(a.top_claims), a.variant_id
    ma.explanation, ma.weights_version, ma.computed_at = a.explanation, a.weights_version, utcnow()
    session.add(ma)
    return Processed(how, el.verdict, a.score)


# ------------------------------------------------------------------------------ scout


@dataclass
class ScoutReport:
    companies: dict[str, list[str]] = field(default_factory=dict)
    boards: list[dict] = field(default_factory=list)
    upserts: Counter = field(default_factory=Counter)
    skipped: Counter = field(default_factory=Counter)
    closed: list[int] = field(default_factory=list)
    extraction: Counter = field(default_factory=Counter)
    verdicts: Counter = field(default_factory=Counter)
    targets: dict | None = None
    pages: dict | None = None


def scout(
    session: Session,
    cfg: Config,
    *,
    only: list[str] | None = None,
    backends: tuple[Backend, ...] | None = None,
    client: httpx.Client | None = None,
    http: httpx.Client | None = None,
) -> ScoutReport:
    """`client` goes to the AI router; `http` fetches the public boards.

    Commits after each complete unit (one board, the pages, one job), so SQLite's write lock is
    never held during a request. If it stops halfway, finished units stay and the next run does
    the rest: upserts are keyed by source id, and every open job is processed each time."""
    rep = ScoutReport()
    entries = companies.load(cfg)
    rep.companies = companies.sync_db(session, entries)
    session.flush()
    own_http = http is None
    http = http or web.client()
    try:
        for e in entries:
            if only and e.id not in only:
                continue
            if e.mode != "auto" or e.ats is None:
                continue
            if not only and not sources.due(session, e.id):
                rep.skipped["board resting after failures"] += 1
                continue
            session.commit()  # the company list, or the previous board and its jobs
            res = boards.fetch(e.ats.kind, e.ats.token, http)
            kept = [p for p in res.postings if prefilter(p) is None]
            new = {p.external_id for p in kept if not _has_text(session, p)}
            for p in kept:
                if p.external_id in new:
                    boards.detail(p, http)  # no write yet: the lock is not held here
            gone = _gone(session, e.id, res, http)
            row = boards.record(session, e.id, res, cfg.raw_dir / "boards",
                                keep_raw=e.origin == "owner" or bool(kept))  # fmt: skip
            info = {"company": e.id, "ats": e.ats.kind, "status": res.status,
                    "jobs": len(res.postings), "kept": 0}  # fmt: skip
            rep.boards.append(info)
            if res.status not in ("ok", "partial"):
                info["error"] = res.error
                continue  # a failed fetch never closes anything
            seen: set[str] = set()
            for p in res.postings:
                why = prefilter(p)
                if why:
                    rep.skipped[why.split(" ")[0] if why.startswith("year") else why] += 1
                    continue
                seen.add(p.external_id)
                u = upsert(session, cfg, source=p.source, external_id=p.external_id,
                           company_id=e.id, company_name=e.name, title=p.title,
                           location=p.all_locations, url=p.url, text=p.text,
                           raw_path=row.snapshot_path, posted_on=p.posted_on,
                           deadline=p.deadline)  # fmt: skip
                rep.upserts[u.how] += 1
                info["kept"] += 1
            if res.status == "partial":
                seen |= _open_ids(session, e.id, e.ats.kind) - gone
            rep.closed += close_missing(session, e.id, e.ats.kind, seen)
        session.commit()
        rep.pages = pages.sync_yaml_pages(session, entries, http)
    finally:
        if own_http:
            http.close()
    session.commit()
    process_all(session, cfg, rep, backends=backends, client=client)
    rep.targets = targets.compute(session, cfg)
    return rep


def _has_text(session: Session, p: boards.Posting) -> bool:
    """The description is stored already (only Oracle needs a request per job)."""
    if p.source != "oracle":
        return False
    opp = session.scalar(select(Opportunity).join(
        OpportunitySource, OpportunitySource.opportunity_id == Opportunity.id).where(
        OpportunitySource.source == p.source,
        OpportunitySource.external_id == p.external_id))  # fmt: skip
    return opp is not None and bool(stored_text(opp))


def _open_ids(session: Session, company_id: str, source: str) -> set[str]:
    return set(session.scalars(select(OpportunitySource.external_id).join(
        Opportunity, Opportunity.id == OpportunitySource.opportunity_id).where(
        Opportunity.company_id == company_id, Opportunity.status != "CLOSED",
        OpportunitySource.source == source)))  # fmt: skip


def _gone(session: Session, company_id: str, res: boards.FetchResult,
          http: httpx.Client) -> set[str]:  # fmt: skip
    """On a list that was cut off, ask the board about each open job that is not in it."""
    if res.status != "partial":
        return set()
    listed = {p.external_id for p in res.postings}
    ids = _open_ids(session, company_id, res.kind) - listed
    _, site = res.token.split("/", 1)
    return {i for i in ids if boards.oracle_gone(
        i, boards.ORACLE_JOB.format(host=i.rsplit("/", 1)[0], site=site, id=""), http)}


def process_all(
    session: Session,
    cfg: Config,
    rep: ScoutReport,
    *,
    backends: tuple[Backend, ...] | None = None,
    client: httpx.Client | None = None,
) -> None:
    prof = scoring.load_profile(session, cfg, implied=True)
    settings = scoring.load_settings(cfg)
    opps = session.scalars(select(Opportunity).where(Opportunity.status != "CLOSED")).all()
    # The free API has a daily budget: India, then remote anywhere, then the newest postings.
    for opp in sorted(opps, key=lambda o: (not roles.is_india(o.location),
                                           not roles.is_remote_unspecified(o.location),
                                           -(o.posted_on or o.first_seen_at.date()).toordinal())):
        r = process(session, cfg, opp, prof, settings, backends=backends, client=client)
        rep.extraction[r.extraction] += 1
        rep.verdicts[r.verdict] += 1
        session.commit()  # the next job may wait for the AI API


# -------------------------------------------------------------------------- manual add


class AddError(Exception):
    pass


def add_manual(
    session: Session,
    cfg: Config,
    *,
    company: str,
    title: str,
    location: str,
    url: str | None = None,
    text: str | None = None,
    backends: tuple[Backend, ...] | None = None,
    client: httpx.Client | None = None,
    http: httpx.Client | None = None,
) -> tuple[Upsert, Processed]:
    """Add a job by URL (public page is fetched) or by pasted text. Never fetches sites the
    tool must not automate; for those, paste the JD text."""
    if url and not text:
        if host := blocked(url):
            raise AddError(f"{host} is never fetched by this tool; paste the JD text (--file)")
        own = http is None
        http = http or web.client()
        try:
            page = web.fetch_page(url, http)
        finally:
            if own:
                http.close()
        if not page.ok or len(page.text) < 200:
            raise AddError(
                f"could not read {url} (status {page.status}, {page.error or 'little text'}); "
                "paste the JD text instead (--file)"
            )
        text = page.text
    if not text:
        raise AddError("give --url or --file")
    row = session.scalar(select(Company).where(Company.name.ilike(company)))
    ext = canonical_url(url) or "text:" + sha256_hex(normalize_text(text))[:16]
    u = upsert(session, cfg, source="manual", external_id=ext,
               company_id=row.id if row else None, company_name=company, title=title,
               location=location, url=url, text=text)  # fmt: skip
    prof = scoring.load_profile(session, cfg, implied=True)
    p = process(session, cfg, u.opp, prof, scoring.load_settings(cfg),
                backends=backends, client=client)  # fmt: skip
    return u, p
