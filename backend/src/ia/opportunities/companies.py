"""config/companies.yaml: load, validate, and mirror into the DB (same pattern as projects.yaml).

The YAML is the owner's list of companies. Whether a company has a posting open is NOT stored
here: it is computed on every scout run (company_targets.flag). `mode` is the owner's override:
  auto              scan the board; flag posting_open or speculative from the results
  speculative_only  never scan for postings (no usable board); always a speculative target
  ignore            skip entirely
"""

from __future__ import annotations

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
from ia.core.models import Company, utcnow

AtsKind = Literal["greenhouse", "lever", "ashby", "oracle", "amazon", "keka"]
Mode = Literal["auto", "speculative_only", "ignore"]
PageKind = Literal["careers", "blog", "engineering", "product"]
_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_TOKEN = re.compile(r"^[A-Za-z0-9._-]+$")
# "<company>/<portal id>"
_KEKA = re.compile(r"^[a-z0-9-]+/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
_ORACLE = re.compile(r"^[a-z0-9.-]+\.oraclecloud\.com/[A-Za-z0-9_-]+$")  # "<host>/<site>"


class Ats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: AtsKind
    token: str

    @model_validator(mode="after")
    def _token(self) -> Ats:
        if self.kind == "oracle":
            if not _ORACLE.match(self.token):
                raise ValueError("oracle token must be <name>.oraclecloud.com/<site>")
        elif self.kind == "keka":
            if not _KEKA.match(self.token):
                raise ValueError("keka token must be <company>/<portal id>")
        elif not _TOKEN.match(self.token):
            raise ValueError("ats token may contain only letters, digits, '.', '_' and '-'")
        return self


class PublicPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    kind: PageKind


class CompanyEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    ats: Ats | None = None
    careers_url: str | None = None
    website: str | None = None
    size: str | None = None  # owner-supplied only, e.g. "1000-5000"
    stage: str | None = None  # owner-supplied only, e.g. "public", "series-c"
    public_pages: list[PublicPage] = Field(default_factory=list)
    mode: Mode = "auto"
    notes: str | None = None
    origin: Literal["owner", "discovered"] = "owner"  # set by load(), never written by hand

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not _ID.match(v):
            raise ValueError("id must be kebab-case: lowercase letters, digits and '-'")
        return v

    @field_validator("careers_url", "website")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        if v is not None and not v.startswith("https://"):
            raise ValueError("URLs must start with https://")
        return v

    @model_validator(mode="after")
    def _board_or_page(self) -> CompanyEntry:
        if self.mode == "auto" and self.ats is None:
            raise ValueError(f"{self.id}: mode auto needs an ats board (or use speculative_only)")
        if self.ats is None and self.careers_url is None:
            raise ValueError(f"{self.id}: give an ats board or a careers_url")
        return self

    @property
    def hash(self) -> str:
        return sha256_hex(canonical_json(self.model_dump(mode="json", exclude={"notes", "origin"})))


class CompaniesFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    companies: list[CompanyEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self) -> CompaniesFile:
        ids: set[str] = set()
        boards: set[tuple[str, str]] = set()
        for c in self.companies:
            if c.id in ids:
                raise ValueError(f"duplicate company id {c.id!r}")
            ids.add(c.id)
            if c.ats:
                key = (c.ats.kind, c.ats.token.lower())
                if key in boards:
                    raise ValueError(f"board {key} listed twice")
                boards.add(key)
        return self


class CompaniesError(Exception):
    pass


def companies_path(cfg: Config) -> Path:
    return cfg.config_dir / "companies.yaml"


def discovered_path(cfg: Config) -> Path:
    """Tool-written list of discovered companies (Phase 4). Never edited by the owner, and the
    owner's companies.yaml is never rewritten by the tool."""
    return cfg.config_dir / "companies.discovered.yaml"


def _read(path: Path) -> list[CompanyEntry]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    try:
        return CompaniesFile.model_validate(data).companies
    except Exception as e:
        raise CompaniesError(f"{path.name}: {e}") from None


def load(cfg: Config, path: Path | None = None) -> list[CompanyEntry]:
    """The owner's companies.yaml, plus discovered companies that are not in it. When a company
    (or its board) is in both files, the owner's entry wins."""
    path = path or companies_path(cfg)
    disc = discovered_path(cfg)
    if not path.exists() and not (path == companies_path(cfg) and disc.exists()):
        raise CompaniesError(
            f"{path} not found. Copy config/companies.example.yaml to config/companies.yaml."
        )
    owner = _read(path) if path.exists() else []
    if path != companies_path(cfg) or not disc.exists():
        return owner
    ids = {c.id for c in owner}
    names = {c.name.lower() for c in owner}
    boards = {(c.ats.kind, c.ats.token.lower()) for c in owner if c.ats}
    out = list(owner)
    for e in _read(disc):
        board = (e.ats.kind, e.ats.token.lower()) if e.ats else None
        if e.id in ids or e.name.lower() in names or (board and board in boards):
            continue
        if board:
            boards.add(board)
        out.append(e.model_copy(update={"origin": "discovered"}))
    return out


def sync_db(session: Session, entries: list[CompanyEntry]) -> dict[str, list[str]]:
    """Mirror entries into `companies`. Returns {"added", "changed", "removed", "unchanged"}.
    A removed company keeps its row (removed_at set), so its history stays readable."""
    by_id = {c.id: c for c in entries}
    rows = {r.id: r for r in session.scalars(select(Company))}
    report: dict[str, list[str]] = {"added": [], "changed": [], "removed": [], "unchanged": []}
    now = utcnow()
    for cid, e in by_id.items():
        row = rows.get(cid)
        fields = dict(
            name=e.name,
            ats_kind=e.ats.kind if e.ats else None,
            ats_token=e.ats.token if e.ats else None,
            careers_url=e.careers_url,
            mode=e.mode,
            origin=e.origin,
            entry_json=canonical_json(e.model_dump(mode="json")),
            entry_hash=e.hash,
        )
        if row is None:
            session.add(Company(id=cid, **fields))
            audit.record(
                session, actor="owner" if e.origin == "owner" else "system",
                action="company_add", entity_type="company",
                entity_id=cid, after=e.mode,
            )  # fmt: skip
            report["added"].append(cid)
        elif row.entry_hash == e.hash and row.removed_at is None:
            row.entry_json = fields["entry_json"]  # notes may differ
            report["unchanged"].append(cid)
        else:
            before = row.mode
            for k, v in fields.items():
                setattr(row, k, v)
            row.removed_at, row.updated_at = None, now
            audit.record(
                session, actor="owner", action="company_change", entity_type="company",
                entity_id=cid, before=before, after=e.mode,
            )  # fmt: skip
            report["changed"].append(cid)
    for cid, row in rows.items():
        if cid not in by_id and row.removed_at is None:
            row.removed_at = now
            audit.record(
                session, actor="owner", action="company_remove", entity_type="company",
                entity_id=cid,
            )  # fmt: skip
            report["removed"].append(cid)
    return report
