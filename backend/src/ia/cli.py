"""`ia` command line. Thin wrappers over the same functions the API uses."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import func, select

from ia.core import doctor as doctor_mod
from ia.core.ai import claude_batch
from ia.core.ai.base import Backend
from ia.core.ai.router import run_task
from ia.core.config import get_config
from ia.core.db import session_scope
from ia.core.models import AiCall, Batch, BatchItem

app = typer.Typer(no_args_is_help=True, add_completion=False, help="Internship Agent CLI")
jd_app = typer.Typer(no_args_is_help=True, help="Job-description tools")
batch_app = typer.Typer(no_args_is_help=True, help="Claude Code batches")
app.add_typer(jd_app, name="jd")
app.add_typer(batch_app, name="batch")


def _add_profile_commands() -> None:
    from ia.cli_profile import profile_app, project_app, resume_app

    app.add_typer(project_app, name="project")
    app.add_typer(resume_app, name="resume")
    app.add_typer(profile_app, name="profile")


def _add_opportunity_commands() -> None:
    from ia.cli_opps import add, alerts, company_app, eval_app, opp_app, scout, targets

    app.command()(scout)
    app.command()(add)
    app.command()(alerts)
    app.command()(targets)
    app.add_typer(opp_app, name="opp")
    app.add_typer(company_app, name="company")
    app.add_typer(eval_app, name="eval")


def _add_outreach_commands() -> None:
    from ia.cli_outreach import contact_app, gmail_app, outreach_app, sync_cmd

    app.add_typer(contact_app, name="contact")
    app.add_typer(outreach_app, name="outreach")
    app.add_typer(gmail_app, name="gmail")
    app.command("sync")(sync_cmd)


def _add_discovery_commands() -> None:
    from ia.cli_discovery import (
        add_x,
        approvals_app,
        company_hide,
        company_snooze,
        daily,
        discover,
        discovered,
        dm_copy,
        dm_reply,
        dm_sent,
        domains_cmd,
        favicons_cmd,
        import_yc,
        issues_cmd,
        propose_contacts,
        schedule_app,
        x_founders,
    )
    from ia.cli_opps import company_app
    from ia.cli_outreach import contact_app, outreach_app

    app.command()(discover)
    app.command()(discovered)
    company_app.command("import-yc")(import_yc)
    company_app.command("hide")(company_hide)
    company_app.command("snooze")(company_snooze)
    contact_app.command("propose")(propose_contacts)
    app.command("add-x")(add_x)
    app.command("x-founders")(x_founders)
    app.command()(daily)
    app.command("domains")(domains_cmd)
    app.command("favicons")(favicons_cmd)
    app.command("issues")(issues_cmd)
    app.add_typer(schedule_app, name="schedule")
    app.add_typer(approvals_app, name="approvals")
    outreach_app.command("dm-copy")(dm_copy)
    outreach_app.command("dm-sent")(dm_sent)
    outreach_app.command("dm-reply")(dm_reply)


def _add_apply_commands() -> None:
    from ia.cli_apply import apply_app, batch_run, sources_cmd

    app.add_typer(apply_app, name="apply")
    app.command("sources")(sources_cmd)
    batch_app.command("run")(batch_run)


_add_profile_commands()
_add_opportunity_commands()
_add_outreach_commands()
_add_discovery_commands()
_add_apply_commands()
console = Console()

STYLE = {"OK": "green", "WARN": "yellow", "FAIL": "red", "SKIP": "dim"}


@app.command()
def doctor(offline: Annotated[bool, typer.Option(help="Skip network checks")] = False) -> None:
    """Check the local environment. Exit code 1 if anything FAILs."""
    checks = doctor_mod.run_all(get_config(), online=not offline)
    table = Table(show_lines=False)
    for col in ("Check", "Status", "Detail", "Fix"):
        table.add_column(col, overflow="fold")
    for c in checks:
        table.add_row(c.name, f"[{STYLE[c.status]}]{c.status}[/]", c.detail, c.fix or "")
    console.print(table)
    if any(c.status == "FAIL" for c in checks):
        raise typer.Exit(1)


@app.command()
def serve(reload: bool = False) -> None:
    """Run the API on 127.0.0.1:8000 (from config)."""
    import uvicorn

    cfg = get_config()
    import threading

    from ia.outreach import approvals

    stop = threading.Event()
    if not reload:  # email approvals: one poller thread beside the API (decision 018)
        threading.Thread(target=approvals.run_loop, args=(cfg, stop), daemon=True).start()
        # approved emails: sent ~15 s after they may go (undo period, window, cap; dec. 025)
        threading.Thread(target=approvals.send_loop, args=(cfg, stop), daemon=True).start()
    try:
        uvicorn.run(
            "ia.api.app:create_app", factory=True, host=cfg.api.host, port=cfg.api.port,
            reload=reload,
        )
    finally:
        stop.set()


@app.command()
def up(rebuild: Annotated[bool, typer.Option(help="Rebuild the dashboard first")] = False) -> None:
    """Start the API and the dashboard in the background (no terminals needed)."""
    from ia import runner

    for line in runner.up(get_config(), rebuild=rebuild):
        console.print(line, markup=False)


@app.command()
def down() -> None:
    """Stop the API and dashboard that `ia up` started."""
    from ia import runner

    for line in runner.down(get_config()):
        console.print(line, markup=False)


@app.command()
def openapi(out: Annotated[Path, typer.Option(help="Where to write openapi.json")]) -> None:
    """Write the API's OpenAPI schema (the frontend generates its TS types from it)."""
    from ia.api.app import create_app

    schema = create_app(get_config()).openapi()
    out.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8", newline="\n")
    console.print(f"wrote {out}")


def _read_jd(path: Path) -> str:
    return path.read_text(encoding="utf-8")


@jd_app.command("extract")
def jd_extract(
    file: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Plain-text JD")],
    title: str | None = None,
    company: str | None = None,
    rules_only: Annotated[bool, typer.Option(help="Use the rules backend only")] = False,
) -> None:
    """Extract requirements from a saved public JD (free API -> rules fallback, cached)."""
    cfg = get_config()
    backends = (Backend.RULES,) if rules_only else None
    with session_scope(cfg) as s:
        res = run_task(
            s,
            cfg,
            "jd_extract",
            {"jd_text": _read_jd(file), "title": title, "company": company},
            backends=backends,
        )
    console.print(
        f"status={res.status} backend={res.backend} provider={res.provider} "
        f"model={res.model} cache_hit={res.cache_hit}"
    )
    if res.output is not None:
        console.print_json(res.output.model_dump_json())


@batch_app.command("export")
def batch_export(
    files: Annotated[list[Path], typer.Argument(exists=True, dir_okay=False)],
    task: str = "jd_extract",
) -> None:
    """Export a batch. Phase 0 supports jd_extract over plain-text JD files."""
    if task != "jd_extract":
        raise typer.BadParameter("Phase 0 can only export jd_extract batches")
    cfg = get_config()
    with session_scope(cfg) as s:
        batch = claude_batch.export_batch(s, cfg, task, [{"jd_text": _read_jd(f)} for f in files])
    console.print(f"Exported batch [bold]{batch.id}[/] ({batch.item_count} tasks) -> {batch.dir}")
    console.print(f"Tell Claude Code:  [bold]process batch {batch.id}[/]")


@batch_app.command("import")
def batch_import(
    batch_id: str,
    no_drafts: Annotated[
        bool, typer.Option("--no-drafts", help="email batches: don't push Gmail drafts yet")
    ] = False,
) -> None:
    """Validate outputs.jsonl for a batch and store valid rows."""
    cfg = get_config()
    with session_scope(cfg) as s:
        report = claude_batch.import_batch(s, cfg, batch_id)
    table = Table(title=f"Import {batch_id}")
    for col in ("line", "task", "result", "item status", "errors"):
        table.add_column(col, overflow="fold")
    for r in report.rows:
        table.add_row(
            str(r.line),
            r.task_id or "-",
            "[green]PASS[/]" if r.ok else "[red]FAIL[/]",
            r.status or "-",
            "; ".join(r.errors),
        )
    console.print(table)
    console.print(
        f"valid={report.valid} invalid={report.invalid} missing={report.missing} "
        f"batch={report.batch_status}"
    )
    from ia.cli_outreach import batch_import_hook

    if no_drafts:
        console.print("drafts not pushed (--no-drafts): `ia outreach drafts` when ready")
    else:
        batch_import_hook(batch_id)
    if report.invalid:
        raise typer.Exit(1)


@batch_app.command("cancel")
def batch_cancel(
    batch_id: str,
    reason: Annotated[
        str, typer.Option(help="Why; stored in the audit log")
    ] = "cancelled by owner",
) -> None:
    """Cancel an EXPORTED or PARTIAL batch. Files and rows are kept; it stops being pending."""
    from ia.core.states import InvalidTransition

    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            claude_batch.cancel_batch(s, batch_id, reason=reason)
    except (ValueError, InvalidTransition) as e:
        console.print(f"[red]{e}[/]")
        raise typer.Exit(1) from None
    console.print(f"Cancelled batch {batch_id}")


@batch_app.command("list")
def batch_list() -> None:
    cfg = get_config()
    with session_scope(cfg) as s:
        table = Table()
        for col in ("batch", "task", "status", "items", "valid"):
            table.add_column(col)
        for b in s.scalars(select(Batch).order_by(Batch.created_at)):
            valid = s.scalar(
                select(func.count()).where(BatchItem.batch_id == b.id, BatchItem.status == "VALID")
            )
            table.add_row(b.id, b.task_type, b.status, str(b.item_count), str(valid))
    console.print(table)


@app.command()
def usage() -> None:
    """AI usage: calls per backend/status, cache hits, 429s, pending batches."""
    cfg = get_config()
    with session_scope(cfg) as s:
        rows = s.execute(
            select(AiCall.backend, AiCall.provider, AiCall.status, func.count()).group_by(
                AiCall.backend, AiCall.provider, AiCall.status
            )
        ).all()
        pending = s.scalar(select(func.count()).where(Batch.status.in_(["EXPORTED", "PARTIAL"])))
    table = Table(title="AI usage")
    for col in ("backend", "provider", "status", "count"):
        table.add_column(col)
    for backend, provider, status, n in rows:
        table.add_row(backend, provider or "-", status, str(n))
    console.print(table)
    hits = sum(n for _, _, st, n in rows if st == "cache_hit")
    r429 = sum(n for _, _, st, n in rows if st == "rate_limited")
    console.print(
        json.dumps({"cache_hits": hits, "rate_limited_429": r429, "pending_batches": pending})
    )


if __name__ == "__main__":
    app()
