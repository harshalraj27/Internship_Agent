"""`ia project`, `ia resume`, `ia profile` commands (Phase 1). Thin wrappers over ia.profile."""

from __future__ import annotations

import json
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import select

from ia.core.config import get_config
from ia.core.db import session_scope
from ia.core.models import Claim, ClaimSkill, Project
from ia.profile import claims as claims_mod
from ia.profile import conflicts as conflicts_mod
from ia.profile import github, tailor, variants, workflow
from ia.profile import projects as projects_mod

project_app = typer.Typer(no_args_is_help=True, help="Projects (config/projects.yaml)")
resume_app = typer.Typer(no_args_is_help=True, help="Resume variants (config/variants.yaml)")
profile_app = typer.Typer(no_args_is_help=True, help="Claim ledger: review, confirm, coverage")
console = Console()


def _fail(msg: str) -> None:
    console.print(f"[red]{msg}[/]")
    raise typer.Exit(1)


# ------------------------------------------------------------------------------ projects


@project_app.command("list")
def project_list() -> None:
    """List projects from projects.yaml with their DB sync state."""
    cfg = get_config()
    with session_scope(cfg) as s:
        report = projects_mod.sync_db(s, cfg)
        t = Table()
        for col in ("id", "status", "kind", "repo", "on_resume", "last_sha", "claims"):
            t.add_column(col)
        for p in projects_mod.load(cfg):
            row = s.get(Project, p.id)
            n = len(list(s.scalars(select(Claim.id).where(Claim.project_id == p.id))))
            t.add_row(
                p.id,
                p.status,
                p.kind,
                p.repo or "-",
                str(p.on_resume),
                (row.last_sha or "-")[:12] if row else "-",
                str(n),
            )
        console.print(t)
        changes = {k: v for k, v in report.items() if v and k != "unchanged"}
        if changes:
            console.print(f"DB mirror: {changes}")


@project_app.command("add")
def project_add(
    id: Annotated[str, typer.Option("--id")],
    name: Annotated[str, typer.Option()],
    status: Annotated[str, typer.Option(help="completed|in_progress|paused|ended")],
    kind: Annotated[str, typer.Option(help="project|research|experience")] = "project",
    repo: Annotated[str | None, typer.Option(help="owner/name")] = None,
    period: Annotated[str | None, typer.Option()] = None,
    on_resume: Annotated[bool, typer.Option()] = False,
    notes: Annotated[str | None, typer.Option()] = None,
    alias: Annotated[list[str] | None, typer.Option(help="repeatable")] = None,
) -> None:
    """Append a project to projects.yaml (comments are kept) and mirror it into the DB."""
    cfg = get_config()
    try:
        entry = projects_mod.ProjectEntry(
            id=id,
            name=name,
            status=status,
            kind=kind,
            repo=repo,
            period=period,
            on_resume=on_resume,
            notes=notes,
            aliases=alias or [],
        )
        projects_mod.append(cfg, entry)
    except Exception as e:
        _fail(str(e))
    with session_scope(cfg) as s:
        console.print(projects_mod.sync_db(s, cfg))


@project_app.command("sync")
def project_sync(
    project_id: str,
    no_batch: Annotated[bool, typer.Option(help="Fetch only; don't queue extraction")] = False,
    reselect: Annotated[bool, typer.Option(help="Re-apply the file selection rule")] = False,
) -> None:
    """Fetch the project's repo at its latest commit (pinned) and queue a claim-extraction
    batch for this project only."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            r = workflow.sync_project(s, cfg, project_id, queue=not no_batch, reselect=reselect)
            if r.repo:
                m = r.repo.manifest
                console.print(
                    f"{r.repo.repo} @ {r.repo.sha} ({r.repo.commit_date})\n"
                    f"  API calls: {r.repo.api_calls} (counted by GitHub: {r.repo.quota_calls})  "
                    f"unchanged since last sync: {r.repo.not_modified}  "
                    f"downloaded: {r.repo.downloaded}  reused from cache: {r.repo.reused}\n"
                    f"  tree files: {m['tree_files']}  selected: {len(m['selected'])}  "
                    f"skipped: {len(m['skipped'])}  cache: {r.repo.folder}"
                )
            else:
                console.print(f"{project_id}: no repo; resume/evidence sources only")
            console.print(f"  extraction: {r.batch_note}")
    except github.RateLimited as e:
        _fail(str(e))
    except (github.GitHubError, projects_mod.ProjectsError, claims_mod.LedgerError) as e:
        _fail(str(e))


@project_app.command("count-tests")
def project_count_tests(
    project_id: str,
    size: Annotated[list[str] | None, typer.Option(help="NAME=N for data-driven lists")] = None,
    basis: Annotated[str, typer.Option(help="Where the sizes come from")] = "",
) -> None:
    """Static pytest count at the pinned SHA, recorded as a computed evidence source."""
    cfg = get_config()
    sizes = {k: int(v) for k, v in (x.split("=", 1) for x in (size or []))}
    with session_scope(cfg) as s:
        tc = workflow.record_test_count(s, cfg, project_id, sizes, basis or "none supplied")
    console.print(
        f"test files {tc.files}, test functions {tc.functions}, "
        f"static count (parametrize expanded) {tc.expanded}, "
        f"unresolved {len(tc.unresolved)}, sizes used {tc.used_sizes}"
    )
    for u in tc.unresolved:
        console.print(f"  unresolved: {u}")


@project_app.command("fetch-file")
def project_fetch_file(project_id: str, path: str, reason: str = "requested") -> None:
    """Fetch one extra file at the pinned SHA (raw URL; no API quota)."""
    cfg = get_config()
    with session_scope(cfg) as s:
        console.print(workflow.fetch_extra_file(s, cfg, project_id, path, reason))


# -------------------------------------------------------------------------------- resume


@resume_app.command("ingest")
def resume_ingest() -> None:
    """Index every variant's claim-bearing lines (bullets, headings, achievement/skill lines)."""
    cfg = get_config()
    with session_scope(cfg) as s:
        for vid, n in variants.ingest(s, cfg).items():
            console.print(f"{vid}: {n} claim-bearing lines indexed")


@resume_app.command("compile")
def resume_compile(variant: Annotated[str | None, typer.Option()] = None) -> None:
    """Compile variants with Tectonic into data/candidate/compiled/<id>/ and compare with the
    owner's PDF (page count + extracted text)."""
    cfg = get_config()
    failed = False
    with session_scope(cfg) as s:
        for v in variants.load_variants(cfg):
            if variant and v.id != variant:
                continue
            r = variants.compile_variant(s, cfg, v)
            ver = r.version
            line = f"{v.id}: compile {'OK' if ver.compile_ok else 'FAILED'}"
            if ver.compile_ok:
                line += f", pages {ver.page_count}, pdf {r.pdf}"
            if ver.owner_page_count is not None:
                line += f"\n  owner PDF pages {ver.owner_page_count}"
                cmp = json.loads(ver.comparison_json or "{}")
                line += (
                    f", word similarity {cmp.get('word_similarity')} "
                    f"({cmp.get('words_ours')} vs {cmp.get('words_owner')} words)"
                )
                if ver.page_count != ver.owner_page_count:
                    line += "  [red]PAGE COUNT MISMATCH[/]"
            console.print(line)
            if not ver.compile_ok:
                failed = True
                console.print(r.stdout_tail)
    if failed:
        raise typer.Exit(1)


@resume_app.command("check")
def resume_check() -> None:
    """Derived variants: reorder/trim only (plus allowed new lines). Page counts: 1."""
    cfg = get_config()
    bad = False
    with session_scope(cfg) as s:
        latest = variants.latest_versions(s)
    for v in variants.load_variants(cfg):
        ver = latest.get(v.id)
        pages = ver.page_count if ver else None
        msg = f"{v.id}: pages {pages if pages is not None else 'not compiled'}"
        if pages is not None and pages != 1:
            msg += " [red](not one page)[/]"
            bad = True
        if ver and ver.owner_page_count is not None:
            msg += f", owner PDF pages {ver.owner_page_count}"
            cmp = json.loads(ver.comparison_json or "{}")
            msg += f", text similarity to owner PDF {cmp.get('word_similarity')}"
        rep = variants.check_derived(cfg, v)
        if rep is not None:
            msg += f"\n  reorder-only vs {v.derived_from}: {'PASS' if rep.ok else 'FAIL'}"
            for n, t in rep.allowed_new:
                msg += f"\n    allowed new line L{n}: {t}"
            for n, t in rep.new_lines:
                msg += f"\n    [red]new/edited text L{n}: {t}[/]"
            for n, t in rep.markup_changes:
                msg += f"\n    markup-only change L{n}: {t}"
            for t in rep.dropped:
                msg += f"\n    not carried over from parent: {t}"
            bad |= not rep.ok
        console.print(msg)
    if bad:
        raise typer.Exit(1)


@resume_app.command("tailor")
def resume_tailor(
    job: int, variant: Annotated[str | None, typer.Option(help="default: recommended")] = None
) -> None:
    """Optional: export a batch that tailors one resume to one job (SPEC §4.5)."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            batch = tailor.export(s, cfg, job, variant)
    except tailor.ERRORS as e:
        _fail(str(e))
    console.print(f"Tell Claude Code:  [bold]process batch {batch.id}[/]")
    console.print(f"Then: ia resume build {job}")


@resume_app.command("build")
def resume_build(job: int) -> None:
    """Write the tailored draft PDF and its report. Your own resume files are only read."""
    try:
        b = tailor.build(get_config(), job)
    except tailor.ERRORS as e:
        _fail(str(e))
    console.print(f"draft:  {b.pdf}\nreport: {b.report}\nsha256: {b.pdf_sha256}", markup=False)
    for n in b.notes:
        console.print(f"note: {n}", markup=False)
    if b.failures:
        _fail("BLOCKED, cannot be approved:\n  " + "\n  ".join(b.failures).replace("[", "\\["))
    console.print(f"Read the report and the PDF, then: ia resume approve {job}")


@resume_app.command("approve")
def resume_approve(job: int) -> None:
    """Owner only: approve this exact tailored PDF by typing the start of its SHA-256."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            sha, errs = tailor.problems(s, cfg, job)
        if errs or sha is None:
            _fail("cannot approve:\n  " + "\n  ".join(errs).replace("[", "\\["))
        d = tailor.folder(cfg, job)
        console.print(f"{d / 'report.md'}\n{d / 'draft.pdf'}\nsha256: {sha}", markup=False)
        typed = typer.prompt("Type the first 8 characters of the hash to approve (or 'no')")
        if typed.strip() != sha[:8]:
            console.print("not approved")
            raise typer.Exit(0)
        with session_scope(cfg) as s:
            final = tailor.approve(s, cfg, job, sha)
    except tailor.ERRORS as e:
        _fail(str(e))
    console.print(f"APPROVED: {final}", markup=False)


@resume_app.command("status")
def resume_status(job: int) -> None:
    """Is the tailored resume for this job approved, and is that approval still valid?"""
    cfg = get_config()
    with session_scope(cfg) as s:
        label, errs = tailor.status(s, cfg, job)
    console.print("\n  ".join([f"job {job}: {label}", *errs]), markup=False)
    if label != "APPROVED":
        raise typer.Exit(1)


# ------------------------------------------------------------------------------- profile


@profile_app.command("extract")
def profile_extract(
    project: Annotated[
        str | None, typer.Option(help="Project id; omit for the profile part")
    ] = None,
) -> None:
    """Queue a claim-extraction batch (one project, or education/achievements/skills)."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            projects_mod.sync_db(s, cfg)
            _, note = workflow.queue_extraction(s, cfg, project)
        console.print(note)
    except (claims_mod.LedgerError, projects_mod.ProjectsError) as e:
        _fail(str(e))


@profile_app.command("review")
def profile_review(
    project: Annotated[str | None, typer.Option()] = None,
    status: Annotated[str | None, typer.Option(help="PROPOSED|CONFIRMED|REJECTED|STALE")] = None,
) -> None:
    """List claims with their sources and quotes."""
    cfg = get_config()
    with session_scope(cfg) as s:
        q = select(Claim).order_by(Claim.id)
        if project:
            q = q.where(Claim.project_id == (None if project == "profile" else project))
        if status:
            q = q.where(Claim.status == status.upper())
        t = Table(show_lines=True)
        for col in ("id", "status", "kind", "text", "source / quote", "skills"):
            t.add_column(col, overflow="fold")
        caveat_for, caveats = claims_mod.caveat_links(s)
        for c in s.scalars(q):
            skills = ", ".join(
                s.scalars(select(ClaimSkill.skill).where(ClaimSkill.claim_id == c.id))
            )
            label = c.kind + (f" ({c.qualifier})" if c.qualifier else "")
            if c.id in caveat_for:
                label += "\nCAVEAT for " + ", ".join(caveat_for[c.id])
            if c.id in caveats:
                label += "\ncaveats: " + ", ".join(caveats[c.id])
            t.add_row(c.id, c.status, label, c.text, f"{c.source_ref}\n“{c.source_quote}”", skills)
        console.print(t)


@profile_app.command("confirm")
def profile_confirm(
    claim_ids: Annotated[list[str] | None, typer.Argument()] = None,
    group: Annotated[str | None, typer.Option(help="self-attested")] = None,
) -> None:
    """Owner action: confirm claims (by id, or the self-attested group in one action)."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            if group:
                ids = claims_mod.confirm_group(s, group)
            else:
                ids = [claims_mod.confirm(s, cid).id for cid in claim_ids or []]
        console.print(f"confirmed {len(ids)}: {', '.join(ids)}")
    except Exception as e:
        _fail(str(e))


@profile_app.command("attest")
def profile_attest(
    text: str,
    kind: Annotated[str, typer.Option(help="availability|project|achievement")] = "availability",
    supersedes: Annotated[str | None, typer.Option(help="old claim to mark STALE")] = None,
    project: Annotated[str | None, typer.Option(help="project id, with --kind project")] = None,
) -> None:
    """Owner statement (e.g. availability) -> PROPOSED claim; confirm it with profile confirm."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            c = claims_mod.attest(s, cfg, kind, text, supersedes=supersedes, project_id=project)
            console.print(f"{c.id} [{c.status}] {c.kind}: {c.text}")
    except claims_mod.LedgerError as e:
        console.print(f"[red]{e}[/]")
        raise typer.Exit(1) from e


@profile_app.command("gaps")
def profile_gaps(top: Annotated[int, typer.Option()] = 15) -> None:
    """Skills open jobs ask for that no confirmed fact shows. If one is true of you, state it with
    `profile attest`; if not, it is something to learn. Changes nothing."""
    from ia.opportunities import scoring

    with session_scope(get_config()) as s:
        t = Table("skill", "jobs asking", "in India or remote")
        for name, n, home in scoring.gaps(s)[:top]:
            t.add_row(name, str(n), str(home))
    console.print(t)


@profile_app.command("reject")
def profile_reject(claim_id: str, reason: Annotated[str, typer.Option()]) -> None:
    cfg = get_config()
    with session_scope(cfg) as s:
        claims_mod.reject(s, claim_id, reason=reason)
    console.print(f"rejected {claim_id}")


@profile_app.command("edit")
def profile_edit(claim_id: str, text: Annotated[str, typer.Option()]) -> None:
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            c = claims_mod.edit(s, cfg, claim_id, text)
            console.print(f"{c.id} -> {c.status}: {c.text}")
    except claims_mod.LedgerError as e:
        _fail(str(e))


@profile_app.command("coverage")
def profile_coverage(variant: Annotated[str | None, typer.Option()] = None) -> None:
    """Every claim-bearing line needs >= 1 CONFIRMED claim backing all its numbers."""
    cfg = get_config()
    with session_scope(cfg) as s:
        for v in variants.load_variants(cfg):
            if variant and v.id != variant:
                continue
            rows = claims_mod.coverage(s, v.id)
            t = Table(title=f"{v.id}", show_lines=False)
            for col in ("line", "kind", "status", "claims", "text"):
                t.add_column(col, overflow="fold")
            for r in rows:
                style = {"OK": "green", "UNMAPPED": "red", "NUMBERS_UNBACKED": "yellow"}[r.status]
                extra = f" missing {r.uncovered_numbers}" if r.uncovered_numbers else ""
                t.add_row(
                    f"L{r.line}",
                    r.kind,
                    f"[{style}]{r.status}[/]{extra}",
                    " ".join(f"{i}({st[0]})" for i, st in r.claims),
                    r.text[:90],
                )
            console.print(t)
            ok = sum(r.status == "OK" for r in rows)
            console.print(
                f"{v.id}: {ok}/{len(rows)} lines OK, "
                f"{sum(r.status == 'UNMAPPED' for r in rows)} unmapped, "
                f"{sum(r.status == 'NUMBERS_UNBACKED' for r in rows)} with unbacked "
                "numbers"
            )


@profile_app.command("conflicts")
def profile_conflicts(
    detect: Annotated[bool, typer.Option(help="Run detectors first")] = True,
) -> None:
    """List conflicts (open and resolved, with resolution notes). Never auto-resolves."""
    cfg = get_config()
    with session_scope(cfg) as s:
        if detect:
            primary = next(v.id for v in variants.load_variants(cfg) if not v.derived_from)
            new = conflicts_mod.detect(s, cfg, primary)
            if new:
                console.print(f"newly detected: {new}")
        t = Table(show_lines=True)
        for col in ("key", "status", "kind", "summary", "resolution note"):
            t.add_column(col, overflow="fold")
        for c in conflicts_mod.list_all(s):
            t.add_row(c.key, c.status, c.kind, c.summary, c.resolution_note or "")
        console.print(t)


@profile_app.command("conflict-add")
def profile_conflict_add(
    key: str,
    summary: Annotated[str, typer.Option()],
    kind: Annotated[str, typer.Option()] = "owner_note",
    project: Annotated[str | None, typer.Option()] = None,
) -> None:
    """Owner action: record a conflict/flag found by review (e.g. attribution, wording)."""
    cfg = get_config()
    with session_scope(cfg) as s:
        conflicts_mod.add_manual(s, key=key, project_id=project, kind=kind, summary=summary)
    console.print(f"recorded {key}")


@profile_app.command("conflict-resolve")
def profile_conflict_resolve(key: str, note: Annotated[str, typer.Option()]) -> None:
    """Owner action: resolve with a note. The conflict stays listed."""
    cfg = get_config()
    with session_scope(cfg) as s:
        conflicts_mod.resolve(s, key, note)
    console.print(f"resolved {key}")


@profile_app.command("caveat")
def profile_caveat(
    caveat_id: str,
    on: Annotated[list[str], typer.Option(help="Result claim this caveat qualifies (repeat)")],
    remove: Annotated[bool, typer.Option(help="Unlink instead of link")] = False,
) -> None:
    """Owner action: mark a CONFIRMED claim as a caveat on result claims (or --remove)."""
    cfg = get_config()
    try:
        with session_scope(cfg) as s:
            fn = claims_mod.remove_caveat if remove else claims_mod.add_caveat
            changed = fn(s, caveat_id, on)
    except claims_mod.LedgerError as e:
        _fail(str(e))
    verb = "unlinked from" if remove else "caveat on"
    console.print(f"{caveat_id} {verb}: {', '.join(changed) or '(no change)'}")


@profile_app.command("retag")
def profile_retag(
    apply: Annotated[bool, typer.Option(help="Write the tags (default: dry run)")] = False,
) -> None:
    """Add skill tags to PROPOSED claims after new aliases (quote AND text must mention it)."""
    cfg = get_config()
    with session_scope(cfg) as s:
        added = claims_mod.retag(s, cfg, apply=apply)
        texts = {c.id: c.text for c in s.scalars(select(Claim).where(Claim.id.in_(added)))}
    t = Table("claim", "added skills", "text", title="applied" if apply else "dry run")
    for cid, skills in added.items():
        t.add_row(cid, ", ".join(skills), texts[cid])
    console.print(t)
    console.print(f"{len(added)} claim(s) {'tagged' if apply else 'would be tagged'}")


@profile_app.command("evidence")
def profile_evidence(skill: str) -> None:
    """Confirmed claims (and their sources) for a skill."""
    cfg = get_config()
    with session_scope(cfg) as s:
        console.print_json(json.dumps(claims_mod.evidence(s, cfg, skill), ensure_ascii=False))
