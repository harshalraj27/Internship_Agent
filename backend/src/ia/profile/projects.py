"""config/projects.yaml: load, validate, append, and mirror into the DB.

The YAML is the single source of truth. The DB keeps a copy of each entry plus a hash, so a
change or a removal can be detected. A changed or removed project marks its claims STALE and
flags the variants whose bullets use them; nothing is deleted.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.config import Config
from ia.core.hashing import canonical_json, sha256_hex
from ia.core.models import Project, utcnow

Status = Literal["completed", "in_progress", "paused", "ended"]
Kind = Literal["project", "research", "experience"]
_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_REPO = re.compile(r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$")


class ProjectEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    status: Status
    kind: Kind
    repo: str | None = None
    period: str | None = None
    on_resume: bool = False
    evidence: list[str] = Field(default_factory=list)
    notes: str | None = None
    aliases: list[str] = Field(default_factory=list)
    historical_metrics: list[str] = Field(default_factory=list)
    blocked_metrics: list[str] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not _ID.match(v):
            raise ValueError("id must be kebab-case: lowercase letters, digits and '-'")
        return v

    @field_validator("repo")
    @classmethod
    def _repo(cls, v: str | None) -> str | None:
        if v is not None and not _REPO.match(v):
            raise ValueError("repo must look like owner/name")
        return v

    @property
    def hash(self) -> str:
        """Hash of everything except `notes` (free text for the owner; not a fact source)."""
        return sha256_hex(canonical_json(self.model_dump(mode="json", exclude={"notes"})))


class ProjectsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projects: list[ProjectEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self) -> ProjectsFile:
        seen: set[str] = set()
        for p in self.projects:
            if p.id in seen:
                raise ValueError(f"duplicate project id {p.id!r}")
            seen.add(p.id)
        return self


class ProjectsError(Exception):
    pass


def projects_path(cfg: Config) -> Path:
    return cfg.config_dir / "projects.yaml"


def load(cfg: Config, path: Path | None = None) -> list[ProjectEntry]:
    path = path or projects_path(cfg)
    if not path.exists():
        raise ProjectsError(
            f"{path} not found. Copy config/projects.example.yaml to config/projects.yaml."
        )
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    try:
        parsed = ProjectsFile.model_validate(data)
    except Exception as e:  # pydantic ValidationError -> readable message
        raise ProjectsError(f"{path.name}: {e}") from None
    missing = [
        f"{p.id}: evidence file {f!r} not in {cfg.evidence_dir}"
        for p in parsed.projects
        for f in p.evidence
        if not (cfg.evidence_dir / f).is_file()
    ]
    if missing:
        raise ProjectsError("; ".join(missing))
    return parsed.projects


def get(cfg: Config, project_id: str) -> ProjectEntry:
    for p in load(cfg):
        if p.id == project_id:
            return p
    raise ProjectsError(f"unknown project {project_id!r}")


def append(cfg: Config, entry: ProjectEntry, path: Path | None = None) -> None:
    """Append an entry as a YAML text block, so the owner's comments survive (re-dumping the
    whole file with PyYAML would drop them). Validates the result before writing."""
    path = path or projects_path(cfg)
    existing = path.read_text(encoding="utf-8") if path.exists() else "projects:\n"
    if path.exists() and any(p.id == entry.id for p in load(cfg, path)):
        raise ProjectsError(f"project {entry.id!r} already exists")
    data = entry.model_dump(mode="json", exclude_defaults=True)
    data = {"id": data.pop("id"), **data}
    block = yaml.safe_dump([data], sort_keys=False, allow_unicode=True, width=100)
    block = "\n".join(("  " + line) if line else line for line in block.splitlines())
    new_text = existing.rstrip("\n") + "\n\n" + block + "\n"
    ProjectsFile.model_validate(yaml.safe_load(new_text))
    path.write_text(new_text, encoding="utf-8", newline="\n")


# ------------------------------------------------------------------ DB mirror + change detect


def sync_db(session: Session, cfg: Config) -> dict[str, list[str]]:
    """Mirror projects.yaml into the DB. Returns {"added", "changed", "removed", "unchanged"}.

    changed/removed -> the project's claims become STALE and affected variants are flagged
    (see claims.mark_project_stale). The YAML entry hash decides "changed"."""
    from ia.profile import claims as claims_mod  # local import: claims imports projects

    entries = {p.id: p for p in load(cfg)}
    rows = {r.id: r for r in session.scalars(select(Project))}
    report: dict[str, list[str]] = {"added": [], "changed": [], "removed": [], "unchanged": []}
    now = utcnow()
    for pid, e in entries.items():
        row = rows.get(pid)
        entry_json = canonical_json(e.model_dump(mode="json"))
        if row is None:
            session.add(
                Project(
                    id=pid,
                    name=e.name,
                    status=e.status,
                    kind=e.kind,
                    repo=e.repo,
                    entry_json=entry_json,
                    entry_hash=e.hash,
                )
            )
            audit.record(
                session,
                actor="owner",
                action="project_add",
                entity_type="project",
                entity_id=pid,
                after=e.status,
            )
            report["added"].append(pid)
        elif row.entry_hash == e.hash and row.removed_at is None:
            if row.entry_json != entry_json:  # only `notes` changed: no staleness
                row.entry_json, row.updated_at = entry_json, now
            report["unchanged"].append(pid)
        else:
            before = json.loads(row.entry_json)
            now_d = e.model_dump(mode="json")
            changed = sorted(k for k in set(before) | set(now_d) if before.get(k) != now_d.get(k))
            row.name, row.status, row.kind, row.repo = e.name, e.status, e.kind, e.repo
            row.entry_json, row.entry_hash = entry_json, e.hash
            row.removed_at, row.updated_at = None, now
            audit.record(
                session,
                actor="owner",
                action="project_change",
                entity_type="project",
                entity_id=pid,
                details={"fields": changed},
            )
            claims_mod.mark_project_stale(session, pid, f"project entry changed: {changed}")
            report["changed"].append(pid)
    for pid, row in rows.items():
        if pid not in entries and row.removed_at is None:
            row.removed_at = now
            audit.record(
                session,
                actor="owner",
                action="project_remove",
                entity_type="project",
                entity_id=pid,
            )
            claims_mod.mark_project_stale(session, pid, "project removed from projects.yaml")
            report["removed"].append(pid)
    return report
