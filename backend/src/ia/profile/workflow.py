"""Multi-step profile operations used by the CLI and API (kept out of the modules they call).

sync_project: mirror projects.yaml -> fetch the repo at its latest SHA -> queue a
claim-extraction batch for that project only (skipped if an identical task is already
queued or imported).
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.ai import cache
from ia.core.ai.base import get_spec
from ia.core.ai.claude_batch import export_batch
from ia.core.config import Config
from ia.core.models import Batch, BatchItem, Project, utcnow
from ia.profile import claims, github
from ia.profile import projects as projects_mod


@dataclass
class SyncReport:
    project_id: str
    repo: github.SyncResult | None
    batch_id: str | None
    batch_note: str


def queue_extraction(
    session: Session, cfg: Config, project_id: str | None
) -> tuple[str | None, str]:
    inp = claims.build_input(session, cfg, project_id)
    h = cache.input_hash(inp)
    existing = session.execute(
        select(BatchItem.batch_id, Batch.status)
        .join(Batch, Batch.id == BatchItem.batch_id)
        .where(
            Batch.task_type == "claim_extract",
            BatchItem.input_hash == h,
            Batch.status != "CANCELLED",
        )
    ).first()
    if existing:
        return None, f"identical task already in batch {existing[0]} ({existing[1]})"
    batch = export_batch(session, cfg, get_spec("claim_extract").name, [inp])
    return (
        batch.id,
        f"queued {batch.id} ({len(inp.sources)} sources, {len(inp.cover_lines)} resume lines)",
    )


def sync_project(
    session: Session,
    cfg: Config,
    project_id: str,
    *,
    queue: bool = True,
    client: httpx.Client | None = None,
    reselect: bool = False,
) -> SyncReport:
    projects_mod.sync_db(session, cfg)
    p = projects_mod.get(cfg, project_id)
    row = session.get(Project, project_id)
    assert row is not None
    result = None
    if p.repo:
        result = github.sync_repo(cfg, p.repo, client=client, reselect=reselect)
        if row.last_sha and row.last_sha != result.sha:
            claims.mark_project_stale(
                session, project_id, f"repo moved {row.last_sha[:7]} -> {result.sha[:7]}"
            )
        row.last_sha, row.last_synced_at = result.sha, utcnow()
        audit.record(
            session,
            actor="owner",
            action="project_sync",
            entity_type="project",
            entity_id=project_id,
            after=result.sha[:12],
            details={"downloaded": result.downloaded, "api_calls": result.api_calls},
        )
    batch_id, note = (None, "not queued (--no-batch)")
    if queue and p.on_resume:
        session.flush()
        batch_id, note = queue_extraction(session, cfg, project_id)
    return SyncReport(project_id, result, batch_id, note)


def record_test_count(
    session: Session, cfg: Config, project_id: str, name_sizes: dict[str, int], basis: str
) -> github.TestCount:
    """Static pytest count over the cached test files at the project's pinned SHA. Writes a
    computed evidence file into the repo cache and lists it in the manifest."""
    p = projects_mod.get(cfg, project_id)
    row = session.get(Project, project_id)
    if not p.repo or row is None or not row.last_sha:
        raise ValueError(f"{project_id}: sync the repo first")
    folder = cfg.repos_dir / p.repo.replace("/", "__", 1) / row.last_sha
    mpath = folder / "manifest.json"
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    sources = {
        e["path"]: (folder / e["local"]).read_text(encoding="utf-8", errors="replace")
        for e in manifest["selected"]
        if e["category"] == "test" and not e.get("error")
    }
    tc = github.count_tests(sources, name_sizes)
    lines = [
        f"# Static pytest count for {p.repo} at {row.last_sha}",
        "# Method: AST over test_*.py files; test functions at module level and in Test*",
        "# classes; @pytest.mark.parametrize cases expanded where statically sized.",
        f"# Sizes supplied for data-driven lists: {json.dumps(name_sizes)} ({basis})",
        f"test_files = {tc.files}",
        f"test_functions = {tc.functions}",
        f"static_count_expanded = {tc.expanded}",
        f"unresolved_parametrize = {len(tc.unresolved)}",
        *[f"  unresolved: {u}" for u in tc.unresolved],
        "per_file:",
        *[f"  {k} = {v}" for k, v in tc.per_file.items()],
    ]
    out = folder / "computed" / "test_count.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    entry = {
        "path": "computed/test_count",
        "local": "computed/test_count.txt",
        "category": "computed",
        "reason": f"static test count ({basis})",
    }
    manifest["computed"] = [
        e for e in manifest.get("computed", []) if e["path"] != entry["path"]
    ] + [entry]
    mpath.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return tc


def fetch_extra_file(
    session: Session,
    cfg: Config,
    project_id: str,
    path: str,
    reason: str,
    client: httpx.Client | None = None,
) -> str:
    """Fetch one more file at the pinned SHA (raw URL, no API quota), e.g. a data manifest the
    selection rule skipped, and list it in the manifest as 'extra' (not a claim source)."""
    p = projects_mod.get(cfg, project_id)
    row = session.get(Project, project_id)
    if not p.repo or row is None or not row.last_sha:
        raise ValueError(f"{project_id}: sync the repo first")
    folder = cfg.repos_dir / p.repo.replace("/", "__", 1) / row.last_sha
    local = folder / "files" / path
    own = client is None
    client = client or httpx.Client(timeout=30.0, follow_redirects=True)
    try:
        if not local.exists():
            r = client.get(f"{github.RAW}/{p.repo}/{row.last_sha}/{path}")
            if r.status_code != 200:
                raise ValueError(f"raw HTTP {r.status_code} for {path}")
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_bytes(r.content)
    finally:
        if own:
            client.close()
    mpath = folder / "manifest.json"
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    entry = {"path": path, "local": f"files/{path}", "category": "extra", "reason": reason}
    manifest["extra"] = [e for e in manifest.get("extra", []) if e["path"] != path] + [entry]
    mpath.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return str(local)
