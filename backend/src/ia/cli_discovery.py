"""Phase 4 CLI: discovery, CSV import, enrichment (pages + board probes)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import select

from ia.core.config import get_config
from ia.core.db import session_scope
from ia.core.models import Company, CompanyTarget, DiscoveredCompany, utcnow
from ia.discovery import enrich as enrich_mod
from ia.discovery import importer
from ia.discovery import settings as dsettings
from ia.opportunities import web

console = Console()


def import_yc(
    csv_path: Annotated[Path, typer.Argument(help="CSV: company,batch,team_size,location,...")],
    enrich: Annotated[bool, typer.Option(help="Fetch pages and probe boards after adding")] = True,
) -> None:
    """Add YC companies from a CSV (skips ones already present) as speculative targets."""
    cfg = get_config()
    st = dsettings.load(cfg)
    with session_scope(cfg) as s:
        res = importer.import_csv(s, cfg, csv_path, st)
        console.print(f"added {len(res['added'])}: {', '.join(res['added']) or '-'}")
        console.print(f"already present {len(res['known'])}: {', '.join(res['known']) or '-'}")
        for x in res["skipped"]:
            console.print(f"[yellow]skipped[/] {x}")
        if enrich and (res["added"] or res["known"]):
            with web.client() as http:
                _print_enrich(enrich_mod.enrich(s, cfg, http, st,
                                                only=res["added"] + res["known"]))  # fmt: skip


def _print_enrich(r: dict) -> None:
    console.print(f"pages stored {r['pages']['stored']}; probed {r['probed']}")
    for b in r["boards"]:
        console.print(f"[green]board[/] {b}")
    for u in r["unverified"]:
        console.print(f"[yellow]unverified board (not linked)[/] {u}")
    for f in r["pages"]["failed"]:
        console.print(f"[dim]page not stored: {f}[/]")


def discover(
    hn: Annotated[bool, typer.Option(help="Also read HN 'Who is hiring?'")] = True,
    enrich: Annotated[bool, typer.Option(help="Fetch pages and probe boards")] = True,
    limit: Annotated[int | None, typer.Option(help="Enrich at most N companies this run")] = None,
) -> None:
    """Find startups: yc-oss hiring.json (+ HN), then pages and board probes for new ones."""
    from ia.discovery import run as run_mod

    cfg = get_config()
    with session_scope(cfg) as s, web.client() as http:
        r = run_mod.discover(s, cfg, http, hn=hn, enrich=enrich, limit=limit)
        for k, v in r["yc"]["sources"].items():
            console.print(f"{k}: {v}")
        console.print(f"new companies: {len(r['yc'].get('added', []))}")
        if r.get("hn"):
            console.print(f"HN: {r['hn']}")
        if r.get("enrich"):
            _print_enrich(r["enrich"])
        if r.get("contacts"):
            _print_contacts(r["contacts"])


def _print_contacts(r: dict) -> None:
    console.print(f"contacts: looked at {r['companies']} companies, {len(r['added'])} addresses "
                  f"added (verbatim, own domain), {r['named']} founder names without address, "
                  f"{r['skipped']} skipped")  # fmt: skip
    for a in r["added"]:
        console.print(f"[green]contact[/] {a}")


def propose_contacts(
    company: Annotated[str | None, typer.Option(help="One company id")] = None,
    limit: Annotated[int | None, typer.Option()] = None,
) -> None:
    """Propose contacts from stored pages, HN posts and GitHub (verbatim addresses only)."""
    from ia.discovery import contacts_auto

    cfg = get_config()
    st = dsettings.load(cfg)
    with session_scope(cfg) as s, web.client() as http:
        _print_contacts(contacts_auto.propose_due(s, cfg, st, http,
                                                  only=[company] if company else None,
                                                  limit=limit))  # fmt: skip


def _rank_value(tg: CompanyTarget | None) -> float:
    """Unclamped total (ties at 100 still ordered); -1 for unscored."""
    if tg is None or tg.score is None:
        return -1.0
    raw = json.loads(tg.signals_json or "{}").get("_raw_score", {}).get("value")
    return float(raw if raw is not None else tg.score)


def discovered(
    bucket: Annotated[str | None, typer.Option(help="INDIA|REMOTE_FRIENDLY|ABROAD_ONSITE")] = None,
    limit: Annotated[int, typer.Option()] = 40,
) -> None:
    """Discovered companies with source, bucket and score."""
    cfg = get_config()
    with session_scope(cfg) as s:
        q = select(DiscoveredCompany, Company, CompanyTarget).join(
            Company, Company.id == DiscoveredCompany.company_id).outerjoin(
            CompanyTarget, CompanyTarget.company_id == Company.id)  # fmt: skip
        if bucket:
            q = q.where(DiscoveredCompany.location_bucket == bucket)
        rows = s.execute(q).all()
        rows.sort(key=lambda r: -_rank_value(r[2]))
        t = Table("id", "source", "bucket", "batch", "size", "score", "elig", "one-liner")
        for m, c, tg in rows[:limit]:
            t.add_row(c.id, m.source, m.location_bucket, m.yc_batch or "-",
                      str(m.team_size or "-"), str(tg.score if tg else "-"),
                      (tg.eligibility if tg else "-"), (m.one_liner or "")[:50])  # fmt: skip
        console.print(t)
        console.print(f"{len(rows)} discovered ({utcnow():%Y-%m-%d})")
