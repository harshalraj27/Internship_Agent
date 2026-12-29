"""`ia scout`, `ia add`, `ia opp ...`, `ia company ...` (Phase 2). Thin wrappers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import select

from ia.core import states
from ia.core.config import get_config
from ia.core.db import session_scope
from ia.core.models import (
    Company,
    CompanyPage,
    CompanyProfile,
    CompanyTarget,
    EligibilityResult,
    JdExtraction,
    MatchAssessment,
    Opportunity,
    OpportunitySource,
)
from ia.opportunities import companies as companies_mod
from ia.opportunities import labels as labels_mod
from ia.opportunities import pages as pages_mod
from ia.opportunities import profiles as profiles_mod
from ia.opportunities import scout as scout_mod
from ia.opportunities import targets as targets_mod
from ia.opportunities import web

opp_app = typer.Typer(no_args_is_help=True, help="Opportunities (open roles)")
company_app = typer.Typer(no_args_is_help=True, help="Companies (config/companies.yaml)")
eval_app = typer.Typer(no_args_is_help=True, help="Evaluation against the owner's labels")
console = Console()
VSTYLE = {"ELIGIBLE": "green", "UNCERTAIN": "yellow", "INELIGIBLE": "red"}


def _fail(msg: str) -> None:
    console.print(f"[red]{msg}[/]")
    raise typer.Exit(1)


def alerts(days: Annotated[int, typer.Option(help="how far back to read")] = 7) -> None:
    """Read job-alert emails (LinkedIn, Wellfound, Internshala, Unstop) and list their
    internships. Opens only those senders' mail, and never the sites."""
    import httpx

    from ia.opportunities import alerts as alerts_mod
    from ia.outreach import gmail

    cfg = get_config()
    try:
        with httpx.Client(timeout=30) as http:
            rep = alerts_mod.scan(cfg, gmail.Gmail(cfg, http), days=days)
    except gmail.GmailError as e:
        _fail(str(e))
    console.print_json(json.dumps(rep.__dict__))


def scout(
    company: Annotated[list[str] | None, typer.Option(help="Only these company ids")] = None,
) -> None:
    """Fetch every `mode: auto` board, update opportunities, extract, check, score."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            rep = scout_mod.scout(s, cfg, only=company)
    except companies_mod.CompaniesError as e:
        _fail(str(e))
    t = Table("company", "ats", "status", "jobs", "kept", title="Boards")
    for b in rep.boards:
        st = b["status"] if b["status"] == "ok" else f"[red]{b['status']}: {b.get('error')}[/]"
        t.add_row(b["company"], b["ats"], st, str(b["jobs"]), str(b["kept"]))
    console.print(t)
    console.print(f"companies: { {k: len(v) for k, v in rep.companies.items()} }")
    console.print(f"opportunities: {dict(rep.upserts)}  closed: {len(rep.closed)}")
    console.print(f"skipped postings: {dict(rep.skipped)}")
    console.print(f"extraction: {dict(rep.extraction)}  eligibility: {dict(rep.verdicts)}")
    if rep.extraction.get("deferred"):
        console.print(
            f"[yellow]{rep.extraction['deferred']} JD(s) deferred: free-API budget used up "
            "(429 cool-down or daily cap). Run `ia scout` again later.[/yellow]"
        )
    if rep.targets:
        console.print(f"companies flagged: {rep.targets}")


def add(
    title: Annotated[str, typer.Option(help="Job title")],
    company: Annotated[str, typer.Option(help="Company name")],
    location: Annotated[str, typer.Option(help="Location as posted")],
    url: Annotated[str | None, typer.Option(help="Public job page (fetched)")] = None,
    file: Annotated[Path | None, typer.Option(help="Pasted JD text file")] = None,
) -> None:
    """Add a job by hand (URL of a public page, or a text file with the pasted JD)."""
    cfg = get_config()
    text = file.read_text(encoding="utf-8") if file else None
    try:
        with session_scope(cfg) as s:
            u, p = scout_mod.add_manual(s, cfg, company=company, title=title,
                                        location=location, url=url, text=text)  # fmt: skip
            oid = u.opp.id
    except scout_mod.AddError as e:
        _fail(str(e))
    console.print(f"opportunity {oid} ({u.how}); extraction {p.extraction}; "
                  f"{p.verdict}; score {p.score:g}")  # fmt: skip


# ------------------------------------------------------------------------------- opps


@opp_app.command("list")
def opp_list(
    all: Annotated[
        bool, typer.Option("--all", help="Include CLOSED, research and INELIGIBLE")
    ] = False,  # noqa: A002, E501
    limit: int = 40,
) -> None:
    """Open roles ranked by score (research and INELIGIBLE hidden unless --all)."""
    cfg = get_config()
    with session_scope(cfg) as s:
        rows = s.execute(
            select(Opportunity, EligibilityResult, MatchAssessment)
            .join(EligibilityResult, EligibilityResult.opportunity_id == Opportunity.id)
            .join(MatchAssessment, MatchAssessment.opportunity_id == Opportunity.id)
            .order_by(MatchAssessment.score.desc())
        ).all()
        t = Table("id", "score", "eligibility", "company", "title", "location", "variant", "status")
        n = 0
        for o, e, m in rows:
            if not all and (o.status == "CLOSED" or e.is_research or e.verdict == "INELIGIBLE"):
                continue
            n += 1
            if n > limit:
                break
            v = f"[{VSTYLE[e.verdict]}]{e.verdict}[/]" + (" research" if e.is_research else "")
            t.add_row(str(o.id), f"{m.score:g}", v, o.company_name, o.title, o.location[:40],
                      m.variant_id or "-", o.status)  # fmt: skip
        console.print(t)


@opp_app.command("show")
def opp_show(opp_id: int) -> None:
    """Everything about one opportunity: sources, eligibility reasons, score breakdown."""
    cfg = get_config()
    with session_scope(cfg) as s:
        o = s.get(Opportunity, opp_id)
        if o is None:
            _fail(f"no opportunity {opp_id}")
        console.print(f"[bold]{o.title}[/] - {o.company_name} - {o.location} [{o.status}]")
        for src in s.scalars(
            select(OpportunitySource).where(OpportunitySource.opportunity_id == o.id)
        ):
            console.print(f"  source {src.source} {src.external_id} {src.url or ''}")
        ex = s.get(JdExtraction, o.id)
        if ex:
            prov = " (provisional)" if ex.provisional else ""
            console.print(f"extraction: {ex.backend}{prov}, {ex.prompt_version}")
        e = s.get(EligibilityResult, o.id)
        if e:
            console.print(f"eligibility: [{VSTYLE[e.verdict]}]{e.verdict}[/]")
            for r in json.loads(e.reasons_json):
                q = f'\n      "{r["quote"]}"' if r.get("quote") else ""
                console.print(f"  - {r['rule']}: {r['verdict']} - {r['reason']}{q}")
        m = s.get(MatchAssessment, o.id)
        if m:
            console.print(m.explanation)
            for d, v in json.loads(m.dims_json).items():
                console.print(f"  {d:18} {v['score']:.2f} x{v['weight']}  {v['note']}")
            for c in json.loads(m.top_claims_json):
                console.print(f"  claim {c['claim_id']} ({c['project']}): {', '.join(c['skills'])}")


def _move(opp_id: int, status: str) -> None:
    cfg = get_config()
    with session_scope(cfg) as s:
        o = s.get(Opportunity, opp_id)
        if o is None:
            _fail(f"no opportunity {opp_id}")
        try:
            states.transition(s, "opportunity", o, str(o.id), status, actor="owner")
        except states.InvalidTransition as e:
            _fail(str(e))
    console.print(f"opportunity {opp_id} -> {status}")


@opp_app.command("shortlist")
def opp_shortlist(opp_id: int) -> None:
    """Owner: move an opportunity to the shortlist."""
    _move(opp_id, "SHORTLISTED")


@opp_app.command("skip")
def opp_skip(opp_id: int) -> None:
    """Owner: skip an opportunity (can be shortlisted later)."""
    _move(opp_id, "SKIPPED")


# --------------------------------------------------------------------------- companies


@company_app.command("list")
def company_list() -> None:
    """Companies from companies.yaml (synced into the DB)."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            rep = companies_mod.sync_db(s, companies_mod.load(cfg))
            rows = s.scalars(select(Company).where(Company.removed_at.is_(None))).all()
            t = Table("id", "name", "board", "mode", "flag (last scout)", "score", "careers_url")
            for c in rows:
                board = f"{c.ats_kind}:{c.ats_token}" if c.ats_kind else "-"
                tg = s.get(CompanyTarget, c.id)
                flag = tg.flag if tg else "[dim]not scouted[/]"
                sc = "-" if not tg or tg.score is None else f"{tg.score:g}"
                t.add_row(c.id, c.name, board, c.mode, flag, sc, c.careers_url or "")
            console.print(t)
    except companies_mod.CompaniesError as e:
        _fail(str(e))
    console.print({k: len(v) for k, v in rep.items()})


@company_app.command("pages")
def company_pages(company_id: str) -> None:
    """Stored public pages for a company and their status."""
    cfg = get_config()
    with session_scope(cfg) as s:
        rows = s.scalars(select(CompanyPage).where(CompanyPage.company_id == company_id)).all()
        t = Table("status", "kind", "url", "title", "chars", "fetched")
        for p in rows:
            t.add_row(p.status, p.kind, p.url, (p.title or "")[:40], str(len(p.text)),
                      p.fetched_at.strftime("%Y-%m-%d"))  # fmt: skip
        console.print(t)


@company_app.command("pages-propose")
def company_pages_propose(
    company_id: str,
    url: str,
    kind: Annotated[str, typer.Option(help="careers|blog|engineering|product")] = "engineering",
) -> None:
    """Fetch-check a public page and store it: approved, or generic by rule (decision 014)."""
    if kind not in ("careers", "blog", "engineering", "product"):
        _fail("kind must be careers|blog|engineering|product")
    cfg = get_config()
    try:
        with session_scope(cfg) as s, web.client() as http:
            row = pages_mod.propose(s, company_id, url, kind, http)
            console.print(f"{row.status}: {url} ({row.http_status}, {len(row.text)} chars, "
                          f"title {row.title!r})")  # fmt: skip
    except pages_mod.PageError as e:
        _fail(str(e))


def _decide(company_id: str, url: str | None, status: str) -> None:
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            done = pages_mod.decide(s, company_id, url, status)
    except pages_mod.PageError as e:
        _fail(str(e))
    for u in done:
        console.print(f"{status}: {u}")


@company_app.command("pages-approve")
def company_pages_approve(
    company_id: str,
    url: Annotated[str | None, typer.Option(help="One URL; default: all proposed")] = None,
) -> None:
    """Owner: approve a generic page (default: all generic/proposed ones)."""
    _decide(company_id, url, "approved")


@company_app.command("pages-reject")
def company_pages_reject(
    company_id: str,
    url: Annotated[str | None, typer.Option(help="One URL; default: all of the company's")] = None,
) -> None:
    """Owner: hide pages (never used or quoted)."""
    _decide(company_id, url, "rejected")


@company_app.command("pages-review")
def company_pages_review() -> None:
    """Apply the auto-accept rule to pages still `proposed` (from before decision 014)."""
    cfg = get_config()
    with session_scope(cfg) as s:
        out = pages_mod.auto_review(s)
    for status, items in out.items():
        for i in items:
            console.print(f"{status}: {i}")


@company_app.command("profile-propose")
def company_profile_propose(
    company_id: str,
    employees: Annotated[int | None, typer.Option(help="headcount as written in the quote")] = None,
    employees_url: Annotated[str | None, typer.Option()] = None,
    employees_quote: Annotated[str | None, typer.Option(help="exact text on that page")] = None,
    stage: Annotated[str | None, typer.Option(help="|".join(profiles_mod.STAGES))] = None,
    stage_url: Annotated[str | None, typer.Option()] = None,
    stage_quote: Annotated[str | None, typer.Option(help="exact text on that page")] = None,
) -> None:
    """Size/stage from public pages; each quote is checked on the fetched page, then the
    values are accepted automatically (decision 014)."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s, web.client() as http:
            profiles_mod.propose(s, http, company_id, employees=employees,
                                 employees_url=employees_url, employees_quote=employees_quote,
                                 stage=stage, stage_url=stage_url,
                                 stage_quote=stage_quote)  # fmt: skip
    except profiles_mod.ProfileError as e:
        _fail(f"{company_id}: {e}")
    console.print(f"accepted {company_id}: employees={employees} stage={stage}")


@company_app.command("profiles")
def company_profiles() -> None:
    """Size and stage per company, with the quoted sources and status."""
    cfg = get_config()
    with session_scope(cfg) as s:
        t = Table("company", "status", "employees", "stage", "sources")
        for p in s.scalars(select(CompanyProfile).order_by(CompanyProfile.company_id)):
            pairs = ((p.employees_url, p.employees_quote), (p.stage_url, p.stage_quote))
            src = "\n".join(f"{u}: “{q}”" for u, q in pairs if u)
            t.add_row(p.company_id, p.status, "-" if p.employees is None else f"{p.employees:,}",
                      p.stage or "-", src)  # fmt: skip
        console.print(t)


def _decide_profile(company_id: str | None, status: str) -> None:
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            done = profiles_mod.decide(s, company_id, status)
            targets_mod.compute(s, cfg)
    except profiles_mod.ProfileError as e:
        _fail(str(e))
    console.print(f"{status}: {', '.join(done)} (speculative scores recomputed)")


@company_app.command("profile-approve")
def company_profile_approve(
    company_id: Annotated[str | None, typer.Argument(help="default: every proposed")] = None,
) -> None:
    """Owner: re-approve a rejected value (default: every proposed one)."""
    _decide_profile(company_id, "approved")


@company_app.command("profile-reject")
def company_profile_reject(
    company_id: Annotated[str | None, typer.Argument(help="default: every proposed")] = None,
) -> None:
    """Owner: reject a company's size/stage (removed from the score)."""
    _decide_profile(company_id, "rejected")


@company_app.command("profile-edit")
def company_profile_edit(
    company_id: str,
    employees: Annotated[int | None, typer.Option()] = None,
    stage: Annotated[str | None, typer.Option(help="|".join(profiles_mod.STAGES))] = None,
) -> None:
    """Owner: set size/stage directly (replaces quoted values; you are the source)."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            profiles_mod.owner_edit(s, company_id, employees=employees, stage=stage)
            targets_mod.compute(s, cfg)
    except profiles_mod.ProfileError as e:
        _fail(str(e))
    console.print(f"{company_id}: employees={employees} stage={stage} (owner_edit)")


@company_app.command("check-urls")
def company_check_urls() -> None:
    """Re-check that every careers_url and public_pages URL in companies.yaml still loads."""
    cfg = get_config()
    try:
        entries = companies_mod.load(cfg)
    except companies_mod.CompaniesError as e:
        _fail(str(e))
    t = Table("company", "url", "result")
    with web.client() as http:
        for e in entries:
            for u in [e.careers_url, *(p.url for p in e.public_pages)]:
                if u:
                    page, why = pages_mod.check(e.name, u, http)
                    t.add_row(e.id, u, f"[red]{why}[/]" if why else f"ok ({page.final_url})")
    console.print(t)


def targets(
    flag: Annotated[str, typer.Option(help="speculative|posting_open|ignored|all")] = "speculative",
    limit: int = 50,
    recompute: Annotated[bool, typer.Option(help="recompute from stored data (no fetch)")] = False,
) -> None:
    """Companies ranked by hiring signal, with the per-signal breakdown."""
    cfg = get_config()
    with session_scope(cfg) as s:
        if recompute:
            targets_mod.compute(s, cfg)
        q = select(CompanyTarget, Company).join(Company, Company.id == CompanyTarget.company_id)
        if flag != "all":
            q = q.where(CompanyTarget.flag == flag)
        rows = s.execute(q).all()
        rows.sort(key=lambda r: (r[0].score is None, -(r[0].score or 0), r[1].id))
        t = Table("company", "flag", "score", *targets_mod.SIGNALS, "size/stage pts",
                  "open interns")  # fmt: skip
        for tg, c in rows[:limit]:
            sig = json.loads(tg.signals_json)
            cells = [
                f"{sig[k]['value']:.2f}" if k in sig else "[dim]n/a[/]" for k in targets_mod.SIGNALS
            ]
            adj = sig.get("_size_stage")
            t.add_row(c.id, tg.flag, "-" if tg.score is None else f"{tg.score:g}", *cells,
                      "[dim]n/a[/]" if adj is None else f"{adj['value']:+g}",
                      str(sig.get("_open_relevant_interns", {}).get("value", 0)))  # fmt: skip
        console.print(t)
        console.print("n/a = no data for that signal; weights are renormalized over the rest. "
                      "size/stage points are added after (startup bonus, large-company "
                      "penalty).")  # fmt: skip


# ------------------------------------------------------------------------------- eval


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.0%}"


@eval_app.command("jds")
def eval_jds(
    min_labels: Annotated[
        int, typer.Option(help="refuse to report below this many relevance labels")
    ] = labels_mod.MIN_LABELS,
) -> None:
    """Eligibility accuracy and precision@10 from the labels set on Job detail pages."""
    cfg = get_config()
    with session_scope(cfg) as s:
        r = labels_mod.evaluate(s)
    console.print(f"labels: {r.labelled} with relevance, {r.eligibility_judged} with an "
                  f"eligibility judgement")  # fmt: skip
    if r.labelled < min_labels:
        _fail(f"need {min_labels} relevance labels before reporting (have {r.labelled}); "
              "label jobs on their detail page")  # fmt: skip
    console.print(f"eligibility accuracy: {_pct(r.accuracy)} "
                  f"({r.eligibility_correct}/{r.eligibility_judged})")  # fmt: skip
    for v, (ok, n) in r.by_verdict.items():
        console.print(f"  {v}: {ok}/{n} correct")
    if r.stale:
        console.print(f"[yellow]{r.stale} judgement(s) were made on an older verdict or rules "
                      "version; re-check those jobs[/]")  # fmt: skip
    t = Table("#", "id", "score", "company", "title", "label")
    for i, row in enumerate(r.top10, 1):
        t.add_row(str(i), str(row["id"]), f"{row['score']:g}", row["company"], row["title"],
                  row["relevance"] or "[dim]unlabelled[/]")  # fmt: skip
    console.print(t)
    judged = len(r.top10) - r.top10_unlabelled
    console.print(f"precision@10 (Open roles default view, over {judged} labelled): "
                  f"strict {_pct(r.p10_strict)} (relevant), lenient {_pct(r.p10_lenient)} "
                  "(relevant + maybe)")  # fmt: skip
    if r.top10_unlabelled:
        console.print(f"[yellow]{r.top10_unlabelled} of the top 10 are unlabelled; label them "
                      "for a full precision@10[/]")  # fmt: skip
    console.print("[dim]Small sample: a sanity check, not a benchmark.[/]")
