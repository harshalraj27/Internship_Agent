"""Phase 4 CLI: discovery, CSV import, enrichment (pages + board probes)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import httpx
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
    """Find startups: yc-oss (hiring or not) + HN, then pages and board probes."""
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


def add_x(
    url: Annotated[str, typer.Option(help="https://x.com/<handle>/status/<id> (never fetched)")],
    company: Annotated[str, typer.Option(help="Company name")],
    as_: Annotated[str, typer.Option("--as", help="opportunity | company")] = "company",
    text: Annotated[str | None, typer.Option(help="The post text, pasted")] = None,
    file: Annotated[Path | None, typer.Option(help="A file with the pasted post text")] = None,
    name: Annotated[str | None, typer.Option(help="Poster's name as shown on X")] = None,
    website: Annotated[str | None, typer.Option(help="Company website, if known")] = None,
    title: Annotated[str | None, typer.Option(help="Job title (opportunity)")] = None,
    location: Annotated[str | None, typer.Option(help="Location as posted")] = None,
) -> None:
    """Add a post you saw on X (pasted text; the tool never opens X)."""
    from ia.discovery import xassist

    body = file.read_text(encoding="utf-8") if file else (text or "")
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            p = xassist.add_x(s, cfg, url=url, text=body, as_=as_, company=company, name=name,
                              website=website, title=title, location=location)  # fmt: skip
            console.print(f"x_post {p.id}: {p.url} -> company {p.company_id}, contact "
                          f"{p.contact_id}" + (f", job {p.opportunity_id}" if p.opportunity_id
                                                else ""))  # fmt: skip
            console.print(f"queue a DM: ia outreach queue {p.contact_id} --kind x_dm")
    except xassist.XError as e:
        console.print(f"[red]{e}[/]")
        raise typer.Exit(1) from None


def dm_copy(outreach_id: int) -> None:
    """Show an X DM to paste into X yourself (marks it copied)."""
    from ia.discovery import xassist

    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            text = xassist.copy_text(s, outreach_id)
    except xassist.XError as e:
        console.print(f"[red]{e}[/]")
        raise typer.Exit(1) from None
    print(text)  # plain, for copying
    console.print(f"[dim]{len(text)} characters. After sending it in X: "
                  f"ia outreach dm-sent {outreach_id}[/]")  # fmt: skip


def dm_sent(outreach_id: int) -> None:
    """You sent the DM in X: record it (counts toward the daily cap)."""
    from ia.discovery import xassist

    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            xassist.mark_sent(s, cfg, outreach_id)
    except xassist.XError as e:
        console.print(f"[red]{e}[/]")
        raise typer.Exit(1) from None
    console.print(f"outreach {outreach_id}: SENT (DM)")


def dm_reply(
    outreach_id: int,
    note: Annotated[str | None, typer.Option(help="What they said, briefly")] = None,
) -> None:
    """They replied to your DM in X."""
    from ia.discovery import xassist

    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            xassist.mark_replied(s, outreach_id, note)
    except xassist.XError as e:
        console.print(f"[red]{e}[/]")
        raise typer.Exit(1) from None
    console.print(f"outreach {outreach_id}: REPLIED")


def x_founders(
    limit: Annotated[int, typer.Option(help="Companies to list")] = 30,
    sent: Annotated[str | None, typer.Option(
        help="You sent the DM in X: company id (with --founder)")] = None,
    founder: Annotated[str | None, typer.Option(help="Founder's name, as listed")] = None,
    fetch: Annotated[bool, typer.Option(
        "--fetch", help="First read YC pages of India/remote companies with no links")] = False,
) -> None:
    """Founders' X profiles at the best-fit companies not contacted yet (links only)."""
    from ia.discovery import xassist, xfounders

    cfg = get_config()
    if sent or founder:
        if not (sent and founder):
            console.print("[red]give both --sent COMPANY and --founder NAME[/]")
            raise typer.Exit(1)
        try:
            with session_scope(cfg) as s:
                oid = xfounders.mark_sent(s, sent, founder).id
        except xassist.XError as e:
            console.print(f"[red]{e}[/]")
            raise typer.Exit(1) from None
        console.print(f"outreach {oid}: SENT (DM)")
        return
    if fetch:
        with session_scope(cfg) as s, web.client() as http:
            typer.echo(json.dumps(xfounders.fetch_links(s, http)))
    with session_scope(cfg) as s:
        r = xfounders.listing(s, cfg, limit)
    for i, x in enumerate(r["items"], 1):
        out = [f"{i}. {x['name']} ({x['company']}): {x['one_liner']}".rstrip(": "),
               f"   {x['location'] or 'location unknown'} | {x['domain']} | "
               f"skills: {', '.join(x['skills']) or '-'} | lead: {x['lead_project'] or '-'}"]
        for f in x["founders"]:
            role = f" ({f['role']})" if f["role"] else ""
            out.append(f"   {f['name']}{role}: {f['x'] or 'no X link stored'}"
                       + (" (company account)" if f["company_account"] else ""))  # fmt: skip
        typer.echo("\n".join(out))
    typer.echo(f"{len(r['items'])} of {r['available']} companies with a founder X link; "
               f"{r['no_x_link']} more target companies have none stored.")  # fmt: skip
    typer.echo('After a DM: ia x-founders --sent COMPANY --founder "NAME"')


def daily(
    force: Annotated[bool, typer.Option(help="Run again even if today's run is done")] = False,
    limit: Annotated[int, typer.Option(help="Companies to enrich / look for contacts")] = 40,
    dry_run: Annotated[bool, typer.Option(
        "--dry-run", help="List top candidates with reasons (local, nothing stored)")] = False,
    top: Annotated[int, typer.Option(help="Candidates to list with --dry-run")] = 10,
) -> None:
    """Sync, scout, discover, enrich, contacts, queue (fit >= threshold, <= cap), one batch.
    Never sends anything."""
    from ia.discovery import daily as daily_mod

    if dry_run:
        p = daily_mod.plan(get_config(), top=top)
        for i, c in enumerate(p.pop("candidates"), 1):
            cap = "" if c["within_cap"] else "  [over today's cap]"
            console.print(f"[bold]{i}. {c['name']}[/] ({c['company']})  score {c['score']} "
                          f"(raw {c['raw']}){cap}")  # fmt: skip
            console.print(f"   passes: {c['gate']}", markup=False)
            console.print(f"   {c['reasons']}", markup=False)
            console.print(f"   contact {c['contact']} from {c['contact_source']}", markup=False)
            console.print(f"   quote: {(c['quote'] or '').replace(chr(10), ' ')}", markup=False)
        console.print_json(json.dumps(p, default=str))
        return
    from ia import runner

    cfg = get_config()
    for line in runner.ensure_up(cfg):  # the dashboard is up by the time you look at it
        console.print(line, markup=False)
    r = daily_mod.run(cfg, force=force, limit=limit)
    if "already" in r:
        console.print(f"daily run for {r['date']} already done ({r['already']}); --force to rerun")
    console.print_json(json.dumps(r, default=str))


def domains_cmd(
    limit: Annotated[int | None, typer.Option(help="max companies (default: config)")] = None,
) -> None:
    """Classify companies' product domain from public text (free API, cached per text)."""
    from ia.discovery import domains
    from ia.opportunities import scoring

    cfg = get_config()
    spec = scoring.load_settings(cfg)["speculative"].get("domain_fit", {})
    console.print(domains.classify_due(cfg, spec, limit=limit))


schedule_app = typer.Typer(no_args_is_help=True, help="Windows Task Scheduler (this user only)")


@schedule_app.command("install")
def schedule_install() -> None:
    """Create/replace the daily (08:30) and approvals-poll tasks."""
    import tempfile

    from ia import schedule

    for line in schedule.install(get_config(), Path(tempfile.mkdtemp(prefix="ia-tasks-"))):
        console.print(line)


@schedule_app.command("remove")
def schedule_remove() -> None:
    from ia import schedule

    for line in schedule.remove(get_config()):
        console.print(line)


@schedule_app.command("status")
def schedule_status() -> None:
    from ia import schedule

    for line in schedule.status(get_config()):
        console.print(line)


@schedule_app.command("show")
def schedule_show() -> None:
    """Print the task definitions that `install` would register (changes nothing)."""
    from ia import schedule

    workdir = Path(schedule.__file__).resolve().parents[2]
    for t in schedule.tasks(get_config()):
        print(schedule.task_xml(t, workdir, schedule.pythonw(), schedule._user()))

def company_hide(
    company_id: str,
    reason: Annotated[str, typer.Option(help="Why (kept in the audit log)")],
    undo: Annotated[bool, typer.Option("--undo", help="Show it again")] = False,
) -> None:
    """Owner: never queue this company automatically (and hide it from Discover)."""
    from ia.core import audit
    from ia.discovery import registry as reg

    cfg = get_config()
    with session_scope(cfg) as s:
        c = s.get(Company, company_id)
        if c is None:
            console.print(f"[red]no company {company_id}[/]")
            raise typer.Exit(1)
        m = s.get(DiscoveredCompany, company_id) or reg.upsert_meta(
            s, company_id, reg.Found(name=c.name, source="owner"))
        m.hidden = not undo
        audit.record(s, actor="owner", action="company_hide" if not undo else "company_unhide",
                     entity_type="company", entity_id=company_id, details={"reason": reason})
    console.print(f"{company_id}: {'shown' if undo else 'hidden (not queued by ia daily)'}")


def company_snooze(
    company_id: str,
    until: Annotated[str | None, typer.Option(help="YYYY-MM-DD: ia daily skips it until then")
                     ] = None,
    reason: Annotated[str, typer.Option(help="Why (kept in the audit log)")] = "",
    pause_followups: Annotated[bool, typer.Option(
        "--pause-followups", help="Also hold due follow-ups until then")] = False,
    wake: Annotated[bool, typer.Option("--wake", help="End the snooze now")] = False,
) -> None:
    """Owner: snooze a company (decision 028). `ia daily` skips it until the date."""
    from datetime import date as _date

    from ia.discovery import snooze
    from ia.outreach import queue

    cfg = get_config()
    with session_scope(cfg) as s:
        if wake:
            snooze.wake(s, company_id)
            console.print(f"{company_id}: snooze ended")
            return
        if not until:
            console.print("[red]give --until YYYY-MM-DD (or --wake)[/]")
            raise typer.Exit(1)
        try:
            st = snooze.snooze(s, company_id, until=_date.fromisoformat(until), reason=reason,
                               today=queue.local_day_start(cfg).date(),
                               pause_followups=pause_followups)  # fmt: skip
        except (snooze.SnoozeError, ValueError) as e:
            console.print(f"[red]{e}[/]")
            raise typer.Exit(1) from None
        extra = ", follow-ups paused" if st.snooze_followups else ""
        console.print(f"{company_id}: snoozed until {st.snoozed_until}{extra}")


def favicons_cmd(
    limit: Annotated[int, typer.Option(help="At most this many companies")] = 40,
    company: Annotated[str | None, typer.Option(help="Only this company id")] = None,
    force: Annotated[bool, typer.Option("--force", help="Fetch again even if cached")] = False,
) -> None:
    """Fetch company favicons from each company's own website into data/favicons/ (never a
    third-party favicon service). Contacted companies first, then best fit."""
    import time

    from ia.discovery import favicons

    cfg = get_config()
    with session_scope(cfg) as s, favicons.client() as http:
        ids = [company] if company else favicons.candidates(s, cfg, limit)
        got = 0
        for i, cid in enumerate(ids):
            r = favicons.fetch_one(s, cfg, http, cid, force=force or bool(company))
            got += r.status == "ok"
            console.print(f"{cid}: {r.status}" + (f" ({r.url})" if r.url else "")
                          + (f" - {r.note}" if r.note else ""))  # fmt: skip
            if i + 1 < len(ids):
                time.sleep(0.5)  # be gentle with small sites
    console.print(f"{got} of {len(ids)} icons cached in {favicons.folder(cfg)}")


def issues_cmd(
    limit: Annotated[int, typer.Option(help="Companies with public code to look at")] = 20,
    company: Annotated[str | None, typer.Option(help="Only this company id")] = None,
) -> None:
    """Open issues in target startups' public code that you could fix (read-only GitHub search;
    nothing is posted). Best-fit companies first."""
    from ia.discovery import issues
    from ia.profile import github

    cfg = get_config()
    n = 0
    last = None
    with session_scope(cfg) as s, httpx.Client(timeout=30, follow_redirects=True) as http:
        try:
            for i in issues.find(s, cfg, http, limit=limit, company=company):
                if i.company_id != last:
                    console.print(f"[bold]{i.company_id}[/] ({i.contact})")
                    last = i.company_id
                n += 1
                console.print(f"  {i.title[:90]}\n    {i.url}\n    {i.why} · {i.language} · "
                              f"{i.stars} stars · {i.comments} comments · opened {i.opened}",
                              markup=False, soft_wrap=True)  # fmt: skip
        except github.RateLimited as e:
            console.print(str(e), markup=False)
    console.print(f"{n} open issues. Read the project's CONTRIBUTING file first: some want you to "
                  "claim an issue, and some refuse code written by AI.")  # fmt: skip


approvals_app = typer.Typer(
    no_args_is_help=True, help="Approve sends by replying to an email (decision 018)"
)


@approvals_app.command("poll")
def approvals_poll() -> None:
    """One cycle: send requests for new drafts, read replies, send approved emails in the window."""
    import httpx

    from ia.outreach import approvals, gmail

    cfg = get_config()
    try:
        with httpx.Client(timeout=30) as http:
            c = approvals.poll(cfg, gmail.Gmail(cfg, http))
    except approvals.Busy as e:
        console.print(f"[yellow]{e}[/yellow]")
        return
    except (gmail.GmailError, approvals.send.SendError) as e:
        approvals.write_heartbeat(cfg, ok=False, error=type(e).__name__)
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1) from None
    approvals.write_heartbeat(cfg, ok=True)
    d = c.as_dict()
    if not d:
        console.print("nothing to do")
    for k, v in d.items():
        for line in v:
            console.print(f"{k}: {line}")


@approvals_app.command("list")
def approvals_list(limit: int = 30) -> None:
    """Recent approval requests and what happened to each."""
    from ia.core.models import ApprovalRequest

    t = Table("id", "outreach", "hash8", "status", "sent", "decided", "result")
    with session_scope(get_config()) as s:
        q = select(ApprovalRequest).order_by(ApprovalRequest.id.desc()).limit(limit)
        for r in s.scalars(q):
            t.add_row(str(r.id), str(r.outreach_id), r.hash8, r.status,
                      f"{r.sent_at:%m-%d %H:%M}" if r.sent_at else "",
                      f"{r.decided_at:%m-%d %H:%M}" if r.decided_at else "",
                      (r.result or "")[:60])  # fmt: skip
    console.print(t)