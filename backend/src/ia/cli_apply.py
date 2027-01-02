"""`ia apply ...`, `ia sources`, `ia batch run` (decisions 032 and 033). Thin wrappers."""

from __future__ import annotations

import json
from typing import Annotated

import httpx
import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import select

from ia.apply import answers, digest, mail, pipeline, report
from ia.core.ai import claude_run
from ia.core.config import get_config
from ia.core.db import session_scope
from ia.core.hashing import sha256_hex
from ia.core.models import Application, ApplicationAnswer, Batch, Opportunity
from ia.opportunities import sources

apply_app = typer.Typer(no_args_is_help=True, help="Applications (never submits)")
console = Console()


def _fail(msg: object) -> None:
    console.print(f"[red]{msg}[/]")
    raise typer.Exit(1)


@apply_app.command("list")
def list_() -> None:
    """Every application with its status."""
    with session_scope(get_config()) as s:
        t = Table("id", "job", "company", "title", "status", "portal")
        for a, o in s.execute(select(Application, Opportunity).join(
                Opportunity, Opportunity.id == Application.opportunity_id).order_by(
                Application.status, Application.id)):  # fmt: skip
            t.add_row(str(a.id), str(o.id), o.company_name, o.title, a.status, a.portal_kind)
    console.print(t)


@apply_app.command()
def show(app_id: int) -> None:
    """Fit, answers, resume and what is missing."""
    cfg = get_config()
    with session_scope(cfg) as s:
        a = s.get(Application, app_id)
        if a is None:
            return _fail(f"no application {app_id}")
        o = s.get(Opportunity, a.opportunity_id)
        assert o is not None
        f = report.fit(s, cfg, o)
        pdf, kind, problems = pipeline.resume(s, cfg, a)
        console.print(f"[bold]{o.company_name}, {o.title}[/]  {a.status}\n{a.portal_url}")
        console.print(f"fit {f.score}, {f.verdict}; {f.urgency_note}; {f.outreach_strategy}",
                      markup=False)  # fmt: skip
        for r in f.requirements:
            console.print(f"  {r.level:<9} {r.name}{' (preferred)' if r.preferred else ''}")
        for label, checks in (("no", f.deal_breakers), ("unknown", f.unknown)):
            for c in checks:
                console.print(f"  {label}: {c.rule}: {c.reason}", markup=False)
        sha = sha256_hex(pdf.read_bytes()) if pdf else None
        console.print(f"resume: {kind} {pdf}\n  sha256 {sha}", markup=False)
        for p in problems + [f"{n['step']}: {n['text']}" for n in json.loads(a.notes_json)]:
            console.print(f"  note: {p}", markup=False)
        for q in s.scalars(select(ApplicationAnswer).where(
                ApplicationAnswer.application_id == app_id)):  # fmt: skip
            console.print(f"  [{q.id}] {q.question[:90]} -> {q.answer or q.kind.upper()}",
                          markup=False)  # fmt: skip


@apply_app.command()
def start(job: int) -> None:
    """Prepare this job, whatever its score (then run `ia apply prepare`)."""
    try:
        with session_scope(get_config()) as s:
            a = pipeline.start(s, job, actor="owner")
            s.flush()
            console.print(f"application {a.id}: {a.status}")
    except pipeline.ApplyError as e:
        _fail(e)


@apply_app.command()
def prepare(
    only: Annotated[int | None, typer.Option(help="Only this application id")] = None,
    new: Annotated[bool | None, typer.Option(
        "--new/--no-new", help="Also start the best new jobs in this run. Default: `enabled` under "
        "\\[apply] in settings.toml (off). With that off, --new asks first.")] = None,
) -> None:  # fmt: skip
    """One pass over the applications you started: research, questions, resume, answers, email
    queue. It starts no new ones unless automatic preparation is on, or you pass --new."""
    cfg = get_config()
    if only is not None and new:
        return _fail("--only works on one application; it cannot be used with --new")
    if new and not cfg.apply.enabled:
        console.print("Automatic preparation is off ([apply] enabled in settings.toml).",
                      markup=False)  # fmt: skip
        typer.confirm(f"Start up to {cfg.apply.per_day} new applications in this run anyway?",
                      abort=True)  # fmt: skip
    with httpx.Client(timeout=30) as http:  # without it the real form is never read
        rep = pipeline.advance(cfg, http, start_new=new, only=only)
    console.print_json(json.dumps(rep.__dict__, default=str))


@apply_app.command()
def approve(app_id: int) -> None:
    """Owner only: type the first 8 characters of the resume's hash to approve that exact PDF."""
    cfg = get_config()
    with session_scope(cfg) as s:
        a = s.get(Application, app_id)
        if a is None:
            return _fail(f"no application {app_id}")
        pdf, kind, problems = pipeline.resume(s, cfg, a)
        if pdf is None:
            return _fail(problems[-1])
        sha = sha256_hex(pdf.read_bytes())
    console.print(f"Open and check this {kind} resume: {pdf}\nsha256 {sha}", markup=False)
    if typer.prompt("First 8 characters of the hash").strip().lower() != sha[:8]:
        return _fail("not approved")
    try:
        with session_scope(cfg) as s:
            pipeline.approve(s, cfg, app_id, sha)
    except pipeline.ApplyError as e:
        return _fail(e)
    console.print(f"approved. `ia apply fill {app_id}` opens the form and attaches this resume "
                  "(some portals upload it at once); you allow sending in the browser's "
                  "Internship Agent tab, then click Submit.")  # fmt: skip


@apply_app.command()
def fill(app_id: int) -> None:
    """Open the approved application's form in a visible browser and fill it. Never submits."""
    from ia.apply import fill as fill_mod

    try:
        rep = fill_mod.run(get_config(), app_id)
    except pipeline.ApplyError as e:
        return _fail(e)
    console.print_json(fill_mod.summary(rep))
    if rep.stopped:
        console.print(f"Filling stopped: {rep.stopped}. Check whether anything was sent.",
                      markup=False)  # fmt: skip
    console.print(f"If you submitted it: ia apply status {app_id} SUBMITTED")


@apply_app.command()
def status(app_id: int, new_status: str) -> None:
    """Record SUBMITTED, INTERVIEW, OFFER, REJECTED, WITHDRAWN or SKIPPED."""
    try:
        with session_scope(get_config()) as s:
            a = pipeline.owner_status(s, app_id, new_status.upper())
            console.print(f"application {a.id}: {a.status}")
    except pipeline.ApplyError as e:
        _fail(e)


@apply_app.command("note")
def note_cmd(app_id: int, text: str) -> None:
    """What to do before an interview for this job; shown once there is one. "" removes it."""
    try:
        with session_scope(get_config()) as s:
            pipeline.interview_note(s, app_id, text)
            console.print(f"application {app_id}: note {'saved' if text.strip() else 'removed'}")
    except pipeline.ApplyError as e:
        _fail(e)


@apply_app.command()
def answer(answer_id: int, text: str) -> None:
    """Your own answer to a question (ids in `ia apply show`). Reused for the same question."""
    try:
        with session_scope(get_config()) as s:
            answers.set_answer(s, answer_id, text)
    except ValueError as e:
        _fail(e)


@apply_app.command("mail")
def mail_cmd(days: Annotated[int, typer.Option(help="How far back to look")] = 30) -> None:
    """Read emails about applications from Gmail (read only) and update their status."""
    from ia.outreach import gmail

    cfg = get_config()
    try:
        with httpx.Client(timeout=30) as http:
            rep = mail.scan(cfg, gmail.Gmail(cfg, http), days=days)
    except gmail.GmailError as e:
        return _fail(e)
    console.print_json(json.dumps(rep.__dict__, default=str))


@apply_app.command("digest")
def digest_cmd() -> None:
    """What the daily email would say now. Sends nothing."""
    cfg = get_config()
    with session_scope(cfg) as s:
        out = digest.text(digest.build(s, cfg), cfg)
    console.print("\n".join(out) if out else "nothing needs you", markup=False)


def sources_cmd(
    state: Annotated[str | None, typer.Option(help="Only this state")] = None,
) -> None:
    """Where jobs come from: monitored, unavailable, manual, unsupported..."""
    with session_scope(get_config()) as s:
        rows = [p for p in sources.overview(s) if state is None or p.state == state]
    t = Table("company", "system", "state", "jobs", "last ok", "detail")
    for p in rows:
        t.add_row(p.company_name, p.kind, p.state, str(p.jobs),
                  f"{p.last_ok:%Y-%m-%d}" if p.last_ok else "", p.detail)  # fmt: skip
    console.print(t)


def batch_run(
    batch_ids: Annotated[list[str] | None, typer.Argument(help="Default: all waiting")] = None,
) -> None:
    """Process waiting batches with Claude Code on this computer (uses your Claude plan).
    Email batches are validated and stay READY; `ia outreach drafts` pushes them to Gmail."""
    cfg = get_config()
    with session_scope(cfg) as s:
        for b in batch_ids or []:
            if s.get(Batch, b) is None:
                return _fail(f"no batch {b}")
    rep = claude_run.run(cfg, batch_ids or None)
    console.print_json(json.dumps(rep.__dict__, default=str))
    if rep.stopped:
        raise typer.Exit(1)
