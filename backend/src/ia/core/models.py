"""ORM models. Phase 0: ai_calls, ai_cache, batches, batch_items, audit_log.
Phase 1: projects, evidence_sources, claims, claim_skills, resume_variants, resume_versions,
variant_bullets, bullet_claims, conflicts.

Schema changes go through Alembic migrations in backend/migrations; keep these in sync.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class AiCall(Base):
    """One row per AI attempt (including cache hits). Stores hashes, never prompt text."""

    __tablename__ = "ai_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    task_type: Mapped[str] = mapped_column(String(64), index=True)
    data_class: Mapped[str] = mapped_column(String(32))
    backend: Mapped[str] = mapped_column(String(32), index=True)
    provider: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(128))
    input_hash: Mapped[str] = mapped_column(String(64), index=True)
    cache_hit: Mapped[bool] = mapped_column(Boolean, default=False)
    # ok | cache_hit | rate_limited | http_error | timeout | invalid_output | no_key | pending
    status: Mapped[str] = mapped_column(String(32))
    http_status: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AiCache(Base):
    """Validated AI outputs. Key excludes backend/model (see docs/decisions/001)."""

    __tablename__ = "ai_cache"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_type: Mapped[str] = mapped_column(String(64), index=True)
    prompt_version: Mapped[str] = mapped_column(String(32))
    schema_hash: Mapped[str] = mapped_column(String(64))
    input_hash: Mapped[str] = mapped_column(String(64))
    backend: Mapped[str] = mapped_column(String(32))
    provider: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(128))
    output_json: Mapped[str] = mapped_column(Text)
    provisional: Mapped[bool] = mapped_column(Boolean, default=False)
    hits: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Batch(Base):
    __tablename__ = "batches"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # e.g. B20261206-001
    task_type: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32))  # see core/states.py BATCH
    dir: Mapped[str] = mapped_column(Text)
    item_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    imported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BatchItem(Base):
    __tablename__ = "batch_items"
    __table_args__ = (UniqueConstraint("batch_id", "task_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str] = mapped_column(String(64))
    input_hash: Mapped[str] = mapped_column(String(64))
    # The trusted copy of the input. Import validates against this, not the file on disk.
    input_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32))  # see core/states.py BATCH_ITEM
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    errors_json: Mapped[str | None] = mapped_column(Text)
    output_json: Mapped[str | None] = mapped_column(Text)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(32))  # owner | system | claude_batch
    action: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[str] = mapped_column(String(64))
    before: Mapped[str | None] = mapped_column(String(64))
    after: Mapped[str | None] = mapped_column(String(64))
    details_json: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------- Phase 1: profile


class Project(Base):
    """Mirror of one entry in config/projects.yaml (the YAML is the source of truth)."""

    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))  # completed | in_progress | paused | ended
    kind: Mapped[str] = mapped_column(String(16))  # project | research | experience
    repo: Mapped[str | None] = mapped_column(String(200))
    entry_json: Mapped[str] = mapped_column(Text)  # canonical JSON of the YAML entry
    entry_hash: Mapped[str] = mapped_column(String(64))
    last_sha: Mapped[str | None] = mapped_column(String(40))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EvidenceSource(Base):
    """A document a claim can quote: a resume, a repo file pinned to a SHA, a computed fact."""

    __tablename__ = "evidence_sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    # resume | repo_file | repo_computed | evidence_file
    kind: Mapped[str] = mapped_column(String(32))
    ref: Mapped[str] = mapped_column(String(400), unique=True)  # e.g. github:o/n@<sha>:README.md
    project_id: Mapped[str | None] = mapped_column(String(64), index=True)
    sha: Mapped[str | None] = mapped_column(String(40))
    path: Mapped[str] = mapped_column(Text)  # local cached file
    content_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Claim(Base):
    __tablename__ = "claims"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # C-AGENTIC-DEBUGGER-003
    project_id: Mapped[str | None] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), index=True)  # see core/states.py CLAIM
    qualifier: Mapped[str | None] = mapped_column(String(16))  # in_progress | historical
    source_id: Mapped[int] = mapped_column(ForeignKey("evidence_sources.id"))
    source_ref: Mapped[str] = mapped_column(String(400))  # pinned ref (+ :L<line> for resumes)
    source_quote: Mapped[str] = mapped_column(Text)
    batch_id: Mapped[str | None] = mapped_column(String(32))
    task_id: Mapped[str | None] = mapped_column(String(64))
    supersedes: Mapped[str | None] = mapped_column(String(64))
    stale_reason: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_by: Mapped[str | None] = mapped_column(String(32))


class ClaimSkill(Base):
    __tablename__ = "claim_skills"

    claim_id: Mapped[str] = mapped_column(
        ForeignKey("claims.id", ondelete="CASCADE"), primary_key=True
    )
    skill: Mapped[str] = mapped_column(String(64), primary_key=True, index=True)


class ClaimCaveat(Base):
    """Owner-marked caveat: `caveat_id` is a limitation that qualifies `target_id` (a result).
    A claim is a caveat if it has any row here. Caveats are context, never a selling point
    (SPEC §4.1); Phase 3's email validator reads these links."""

    __tablename__ = "claim_caveats"

    caveat_id: Mapped[str] = mapped_column(
        ForeignKey("claims.id", ondelete="CASCADE"), primary_key=True
    )
    target_id: Mapped[str] = mapped_column(
        ForeignKey("claims.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ResumeVariant(Base):
    __tablename__ = "resume_variants"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    file: Mapped[str] = mapped_column(Text)
    owner_pdf: Mapped[str | None] = mapped_column(Text)
    role_families_json: Mapped[str] = mapped_column(Text)
    derived_from: Mapped[str | None] = mapped_column(String(64))
    tex_hash: Mapped[str | None] = mapped_column(String(64))
    flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    flag_reason: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ResumeVersion(Base):
    """One compile of a variant: hashes, page count, log tail, comparison with the owner PDF."""

    __tablename__ = "resume_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    variant_id: Mapped[str] = mapped_column(ForeignKey("resume_variants.id"), index=True)
    tex_hash: Mapped[str] = mapped_column(String(64))
    pdf_hash: Mapped[str | None] = mapped_column(String(64))
    pdf_path: Mapped[str | None] = mapped_column(Text)
    page_count: Mapped[int | None] = mapped_column(Integer)
    compile_ok: Mapped[bool] = mapped_column(Boolean)
    log_tail: Mapped[str | None] = mapped_column(Text)
    owner_pdf_hash: Mapped[str | None] = mapped_column(String(64))
    owner_page_count: Mapped[int | None] = mapped_column(Integer)
    comparison_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VariantBullet(Base):
    """A claim-bearing line of a variant (bullet, heading, achievement/skill line)."""

    __tablename__ = "variant_bullets"
    __table_args__ = (UniqueConstraint("variant_id", "line"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    variant_id: Mapped[str] = mapped_column(ForeignKey("resume_variants.id"), index=True)
    line: Mapped[int] = mapped_column(Integer)
    section: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(32))
    project_id: Mapped[str | None] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    text_hash: Mapped[str] = mapped_column(String(64), index=True)


class BulletClaim(Base):
    """Bullet text (by hash, so it carries across variants) -> claim that backs it."""

    __tablename__ = "bullet_claims"

    text_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    claim_id: Mapped[str] = mapped_column(
        ForeignKey("claims.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class Conflict(Base):
    __tablename__ = "conflicts"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(200), unique=True)  # stable, for idempotent detection
    project_id: Mapped[str | None] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    summary: Mapped[str] = mapped_column(Text)
    details_json: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))  # open | resolved | withdrawn
    resolution_note: Mapped[str | None] = mapped_column(Text)
    resolved_by: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
