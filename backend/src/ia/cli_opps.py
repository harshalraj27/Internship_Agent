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
    EligibilityResult,
    JdExtraction,
    MatchAssessment,
    Opportunity,
    OpportunitySource,
)
from ia.opportunities import companies as companies_mod
from ia.opportunities import scout as scout_mod

opp_app = typer.Typer(no_args_is_help=True, help="Opportunities (open roles)")
company_app = typer.Typer(no_args_is_help=True, help="Companies (config/companies.yaml)")
console = Console()
VSTYLE = {"ELIGIBLE": "green", "UNCERTAIN": "yellow", "INELIGIBLE": "red"}


def _fail(msg: str) -> None:
    console.print(f"[red]{msg}[/]")
    raise typer.Exit(1)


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
            t = Table("id", "name", "board", "mode", "careers_url")
            for c in rows:
                board = f"{c.ats_kind}:{c.ats_token}" if c.ats_kind else "-"
                t.add_row(c.id, c.name, board, c.mode, c.careers_url or "")
            console.print(t)
    except companies_mod.CompaniesError as e:
        _fail(str(e))
    console.print({k: len(v) for k, v in rep.items()})
