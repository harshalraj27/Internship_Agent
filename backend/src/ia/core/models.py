"""ORM models. Phase 0: ai_calls, ai_cache, batches, batch_items, audit_log.
Phase 1: projects, evidence_sources, claims, claim_skills, resume_variants, resume_versions,
variant_bullets, bullet_claims, conflicts, claim_caveats.
Phase 2: companies, board_fetches, opportunities, opportunity_sources, jd_extractions,
eligibility_results, match_assessments, company_targets, company_pages.
Phase 2 follow-ups: jd_labels, company_profiles.
Phase 3: contacts, outreach, email_drafts, approvals, email_events (follow-ups are outreach rows
of kind `followup` with a parent; decision 015).
Phase 4: discovered_companies, discovery_fetches, hn_posts, contact_evidence, x_posts,
daily_runs, approval_requests.
Decision 032: applications, application_answers, application_events.

Schema changes go through Alembic migrations in backend/migrations; keep these in sync.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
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
    # resume | repo_file | repo_computed | evidence_file | owner_statement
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


# ---------------------------------------------------------------- Phase 2: opportunities


class Company(Base):
    """Mirror of one entry in config/companies.yaml (the YAML is the source of truth).
    "posting open" vs "speculative" is computed per scout run (company_targets), never stored
    in the YAML; `mode` is the owner's override."""

    __tablename__ = "companies"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    ats_kind: Mapped[str | None] = mapped_column(String(16))  # greenhouse | lever | ashby
    ats_token: Mapped[str | None] = mapped_column(String(100))
    careers_url: Mapped[str | None] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(String(20))  # auto | speculative_only | ignore
    entry_json: Mapped[str] = mapped_column(Text)
    entry_hash: Mapped[str] = mapped_column(String(64))
    origin: Mapped[str] = mapped_column(String(16), default="owner")  # owner | discovered
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CompanyState(Base):
    """Owner state per company that is not in companies.yaml (decision 028). `alumni` is a tick
    the owner sets by hand; the tool never looks for alumni (that would mean reading LinkedIn).
    `snoozed_until`: `ia daily` skips the company until that date (dashboard step 10)."""

    __tablename__ = "company_state"

    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), primary_key=True)
    alumni: Mapped[bool] = mapped_column(Boolean, default=False)
    alumni_note: Mapped[str | None] = mapped_column(Text)
    snoozed_until: Mapped[date | None] = mapped_column(Date)
    snooze_followups: Mapped[bool] = mapped_column(Boolean, default=False)
    snooze_reason: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BoardFetch(Base):
    """One fetch of a company's public job board. The raw JSON is kept (gzip) as a snapshot;
    `summary_json` holds the counts the hiring signals use (so history needs no re-parse)."""

    __tablename__ = "board_fetches"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), index=True)
    ats_kind: Mapped[str] = mapped_column(String(16))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(16))  # ok | http_error | error
    http_status: Mapped[int | None] = mapped_column(Integer)
    job_count: Mapped[int] = mapped_column(Integer, default=0)
    snapshot_path: Mapped[str | None] = mapped_column(Text)
    snapshot_hash: Mapped[str | None] = mapped_column(String(64))
    summary_json: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)


class Opportunity(Base):
    __tablename__ = "opportunities"

    id: Mapped[int] = mapped_column(primary_key=True)
    dedupe_key: Mapped[str] = mapped_column(String(64), unique=True)
    company_id: Mapped[str | None] = mapped_column(ForeignKey("companies.id"), index=True)
    company_name: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    location: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    role_family: Mapped[str] = mapped_column(String(32))
    jd_path: Mapped[str] = mapped_column(Text)  # data/raw/jds/<hash>.txt
    jd_hash: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(16), index=True)  # see core/states.py OPPORTUNITY
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    posted_on: Mapped[date | None] = mapped_column(Date)  # as the source states it
    deadline: Mapped[date | None] = mapped_column(Date)  # stated by the source or the JD
    deadline_quote: Mapped[str | None] = mapped_column(Text)  # the JD sentence, if from the JD
    changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # JD text changed
    reposted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # after CLOSED


class OpportunitySource(Base):
    __tablename__ = "opportunity_sources"
    __table_args__ = (UniqueConstraint("source", "external_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(16))  # greenhouse | lever | ashby | manual
    external_id: Mapped[str] = mapped_column(String(200))
    url: Mapped[str | None] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    raw_path: Mapped[str | None] = mapped_column(Text)


class JdExtraction(Base):
    """The jd_extract result used for an opportunity (latest for its JD text)."""

    __tablename__ = "jd_extractions"

    opportunity_id: Mapped[int] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), primary_key=True
    )
    input_hash: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(32))
    backend: Mapped[str] = mapped_column(String(32))
    provisional: Mapped[bool] = mapped_column(Boolean, default=False)
    output_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EligibilityResult(Base):
    __tablename__ = "eligibility_results"

    opportunity_id: Mapped[int] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), primary_key=True
    )
    verdict: Mapped[str] = mapped_column(String(16), index=True)  # ELIGIBLE|INELIGIBLE|UNCERTAIN
    reasons_json: Mapped[str] = mapped_column(Text)  # [{rule, verdict, reason, quote}]
    is_research: Mapped[bool] = mapped_column(Boolean, default=False)
    rules_version: Mapped[str] = mapped_column(String(16))
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MatchAssessment(Base):
    __tablename__ = "match_assessments"

    opportunity_id: Mapped[int] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), primary_key=True
    )
    score: Mapped[float] = mapped_column()
    dims_json: Mapped[str] = mapped_column(Text)  # {dimension: {score, weight, note}}
    matched_json: Mapped[str] = mapped_column(Text)
    missing_json: Mapped[str] = mapped_column(Text)
    top_claims_json: Mapped[str] = mapped_column(Text)
    variant_id: Mapped[str | None] = mapped_column(String(64))
    explanation: Mapped[str] = mapped_column(Text)
    weights_version: Mapped[str] = mapped_column(String(64))
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CompanyTarget(Base):
    """Per-company result of the last scout: the computed flag and the hiring-signal score."""

    __tablename__ = "company_targets"

    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), primary_key=True)
    flag: Mapped[str] = mapped_column(String(16))  # posting_open | speculative | ignored
    eligibility: Mapped[str] = mapped_column(String(16))  # UNCERTAIN for speculative
    eligibility_reason: Mapped[str | None] = mapped_column(Text)
    score: Mapped[float | None] = mapped_column()
    signals_json: Mapped[str] = mapped_column(Text)
    weights_version: Mapped[str] = mapped_column(String(64))
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CompanyPage(Base):
    """A public page of a company (blog, careers, product). Proposed by Claude Code after a
    fetch check, approved by the owner. Its stored text is what Phase 3 may quote."""

    __tablename__ = "company_pages"
    __table_args__ = (UniqueConstraint("company_id", "url"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), index=True)
    url: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16))  # careers | blog | engineering | product
    status: Mapped[str] = mapped_column(String(16))  # proposed | approved | rejected
    http_status: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class JdLabel(Base):
    """The owner's label on a job, set while browsing (eval: `ia eval jds`). The verdict and
    score at labelling time are kept, so accuracy is measured against what the owner saw."""

    __tablename__ = "jd_labels"

    opportunity_id: Mapped[int] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), primary_key=True
    )
    relevance: Mapped[str | None] = mapped_column(String(16))  # relevant | maybe | no
    eligibility_correct: Mapped[bool | None] = mapped_column(Boolean)
    verdict_at_label: Mapped[str | None] = mapped_column(String(16))
    rules_version_at_label: Mapped[str | None] = mapped_column(String(16))
    score_at_label: Mapped[float | None] = mapped_column()
    labelled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CompanyProfile(Base):
    """Company size and funding stage, each with the public page and exact quote it came from.
    Proposed by Claude Code (the quote is checked against the fetched page), approved by the
    owner; only approved values change the speculative score."""

    __tablename__ = "company_profiles"

    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), primary_key=True)
    employees: Mapped[int | None] = mapped_column(Integer)
    employees_url: Mapped[str | None] = mapped_column(Text)
    employees_quote: Mapped[str | None] = mapped_column(Text)
    stage: Mapped[str | None] = mapped_column(String(16))
    stage_url: Mapped[str | None] = mapped_column(Text)
    stage_quote: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))  # proposed | approved | rejected
    proposed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------- Phase 3: outreach


class Contact(Base):
    """A person (or shared inbox) the owner found. Added by the owner only; `source` says where
    (required). The tool never guesses, permutes or scrapes addresses. No email = not sendable."""

    __tablename__ = "contacts"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    role: Mapped[str | None] = mapped_column(Text)
    company_id: Mapped[str | None] = mapped_column(ForeignKey("companies.id"), index=True)
    company_name: Mapped[str] = mapped_column(Text)
    greet_as: Mapped[str] = mapped_column(Text)  # "Hi <greet_as>,"
    source: Mapped[str] = mapped_column(Text)  # where the owner found the person/address
    source_url: Mapped[str | None] = mapped_column(Text)
    found_on: Mapped[str | None] = mapped_column(String(10))  # YYYY-MM-DD
    relevance_note: Mapped[str | None] = mapped_column(Text)  # "why this person"
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | blacklisted
    origin: Mapped[str] = mapped_column(String(16), default="owner")  # owner | auto (Phase 4)
    priority: Mapped[int] = mapped_column(Integer, default=50)  # lower = preferred (proposals)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Outreach(Base):
    """One email to one contact: for a job (cold/referral/application), a speculative company
    target, or a follow-up of an earlier outreach. State machine: core/states.py OUTREACH."""

    __tablename__ = "outreach"
    __table_args__ = (
        UniqueConstraint("opportunity_id", "contact_id", "kind"),
        Index(
            "uq_outreach_company_contact_kind",
            "company_id",
            "contact_id",
            "kind",
            unique=True,
            sqlite_where=text("opportunity_id IS NULL AND parent_id IS NULL"),
        ),
        Index(
            "uq_outreach_followup",
            "parent_id",
            unique=True,
            sqlite_where=text("parent_id IS NOT NULL"),
        ),  # fmt: skip
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # cold|referral|application|speculative|followup
    opportunity_id: Mapped[int | None] = mapped_column(ForeignKey("opportunities.id"), index=True)
    company_id: Mapped[str | None] = mapped_column(ForeignKey("companies.id"), index=True)
    company_name: Mapped[str] = mapped_column(Text)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id"), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("outreach.id"))
    status: Mapped[str] = mapped_column(String(24), index=True)
    variant_id: Mapped[str | None] = mapped_column(String(64))
    batch_id: Mapped[str | None] = mapped_column(String(32))
    task_id: Mapped[str | None] = mapped_column(String(64))
    compose_attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_errors_json: Mapped[str | None] = mapped_column(Text)
    cooldown_override: Mapped[str | None] = mapped_column(Text)  # owner's typed reason
    owner_notes: Mapped[str | None] = mapped_column(Text)  # REVISE notes for the next batch
    dm_copied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # x_dm only
    skip_reason: Mapped[str | None] = mapped_column(String(32))  # manual.SKIP_REASONS, on cancel
    reply_outcome: Mapped[str | None] = mapped_column(String(24))  # manual.OUTCOMES, owner tag
    gmail_message_id: Mapped[str | None] = mapped_column(String(64))
    gmail_thread_id: Mapped[str | None] = mapped_column(String(64), index=True)
    send_attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EmailDraft(Base):
    """One version of an email. The newest version of an outreach is the current one.
    `content_hash` is the normalized hash (to, subject, plain body, attachment SHA-256s) of
    what was put in the Gmail draft; approval must match it."""

    __tablename__ = "email_drafts"
    __table_args__ = (UniqueConstraint("outreach_id", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    outreach_id: Mapped[int] = mapped_column(ForeignKey("outreach.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    origin: Mapped[str] = mapped_column(String(16))  # claude_batch | owner_edit | owner_dictated
    subject: Mapped[str] = mapped_column(Text)
    sentences_json: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)  # greeting + sentences + signature, plain text
    errors_json: Mapped[str] = mapped_column(Text, default="[]")
    override_reason: Mapped[str | None] = mapped_column(Text)
    attachment_path: Mapped[str | None] = mapped_column(Text)
    attachment_name: Mapped[str | None] = mapped_column(Text)
    attachment_sha256: Mapped[str | None] = mapped_column(String(64))
    gmail_draft_id: Mapped[str | None] = mapped_column(String(64))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Approval(Base):
    """The owner's approval of one exact content hash. Consumed by exactly one send attempt."""

    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(primary_key=True)
    outreach_id: Mapped[int] = mapped_column(ForeignKey("outreach.id"), index=True)
    draft_id: Mapped[int] = mapped_column(ForeignKey("email_drafts.id"))
    content_hash: Mapped[str] = mapped_column(String(64))
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[str | None] = mapped_column(String(24))  # sent | not_sent | unknown


class EmailEvent(Base):
    """What happened in Gmail: draft created/updated, send attempt, sent, reconcile, reply,
    bounce. Stores IDs and short details, never message bodies of replies."""

    __tablename__ = "email_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    outreach_id: Mapped[int] = mapped_column(ForeignKey("outreach.id"), index=True)
    kind: Mapped[str] = mapped_column(String(24))
    gmail_message_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    details_json: Mapped[str | None] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---------------------------------------------------------------- Phase 4: discovery


class DiscoveredCompany(Base):
    """What discovery knows about a company it added (or saw) beyond companies.yaml: where it
    came from, YC metadata, and the location bucket. One row per company."""

    __tablename__ = "discovered_companies"

    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), primary_key=True)
    source: Mapped[str] = mapped_column(String(16))  # yc_oss | hn | csv | x
    yc_slug: Mapped[str | None] = mapped_column(String(128), index=True)
    yc_batch: Mapped[str | None] = mapped_column(String(32))
    team_size: Mapped[int | None] = mapped_column(Integer)
    locations: Mapped[str | None] = mapped_column(Text)
    location_bucket: Mapped[str] = mapped_column(String(16))  # INDIA|REMOTE_FRIENDLY|ABROAD_ONSITE
    one_liner: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    tags_json: Mapped[str] = mapped_column(Text, default="[]")
    website: Mapped[str | None] = mapped_column(Text)
    yc_page: Mapped[str | None] = mapped_column(Text)
    is_hiring: Mapped[bool] = mapped_column(Boolean, default=False)
    probe_json: Mapped[str | None] = mapped_column(Text)  # board probe result
    # {"founders": [{name, title, links}], "company": {github, x, linkedin}, "elsewhere": [...]}
    links_json: Mapped[str | None] = mapped_column(Text)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)  # owner: hide from Discover
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DiscoveryFetch(Base):
    """One fetch of a discovery source (yc-oss file, HN thread). Same content hash = no-op."""

    __tablename__ = "discovery_fetches"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(32))  # yc_hiring | yc_all | hn_thread
    key: Mapped[str] = mapped_column(String(64))  # e.g. date, or HN thread id
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(16))  # ok | unchanged | error
    content_hash: Mapped[str | None] = mapped_column(String(64))
    snapshot_path: Mapped[str | None] = mapped_column(Text)
    item_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)


class HnPost(Base):
    """A top-level comment of an "Ask HN: Who is hiring?" thread, parsed by rules."""

    __tablename__ = "hn_posts"

    id: Mapped[int] = mapped_column(primary_key=True)  # HN item id
    thread_id: Mapped[int] = mapped_column(Integer, index=True)
    month: Mapped[str] = mapped_column(String(7))  # YYYY-MM
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    company_name: Mapped[str | None] = mapped_column(Text)
    company_id: Mapped[str | None] = mapped_column(ForeignKey("companies.id"), index=True)
    text: Mapped[str] = mapped_column(Text)  # plain text of the post (third-party; never to AI)
    header: Mapped[str | None] = mapped_column(Text)  # first line
    intern: Mapped[bool] = mapped_column(Boolean, default=False)
    remote: Mapped[bool] = mapped_column(Boolean, default=False)
    onsite: Mapped[bool] = mapped_column(Boolean, default=False)
    india: Mapped[bool] = mapped_column(Boolean, default=False)
    url: Mapped[str | None] = mapped_column(Text)
    location_bucket: Mapped[str | None] = mapped_column(String(16))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ContactEvidence(Base):
    """Where an automatically proposed contact's address (or name) was seen, verbatim."""

    __tablename__ = "contact_evidence"

    id: Mapped[int] = mapped_column(primary_key=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id"), index=True)
    source_kind: Mapped[str] = mapped_column(String(16))  # page | hn_post | github | yc_page
    url: Mapped[str] = mapped_column(Text)
    quote: Mapped[str] = mapped_column(Text)  # exact text around the address/name
    page_id: Mapped[int | None] = mapped_column(ForeignKey("company_pages.id"))
    hn_post_id: Mapped[int | None] = mapped_column(ForeignKey("hn_posts.id"))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class XPost(Base):
    """A post the owner pasted from X (the tool never fetches X)."""

    __tablename__ = "x_posts"

    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(Text, unique=True)
    handle: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    posted_on: Mapped[str | None] = mapped_column(String(10))
    classified_as: Mapped[str] = mapped_column(String(16))  # opportunity | company
    opportunity_id: Mapped[int | None] = mapped_column(ForeignKey("opportunities.id"))
    company_id: Mapped[str | None] = mapped_column(ForeignKey("companies.id"))
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DailyRun(Base):
    """One `ia daily` run per local date (idempotency key)."""

    __tablename__ = "daily_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_date: Mapped[str] = mapped_column(String(10), unique=True)  # YYYY-MM-DD (local)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))  # running | ok | partial | error
    summary_json: Mapped[str] = mapped_column(Text, default="{}")
    batch_id: Mapped[str | None] = mapped_column(String(32))


class ApprovalRequest(Base):
    """An approval-request email the tool sent to the owner for one exact draft (step 9)."""

    __tablename__ = "approval_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    outreach_id: Mapped[int] = mapped_column(ForeignKey("outreach.id"), index=True)
    draft_id: Mapped[int] = mapped_column(ForeignKey("email_drafts.id"))
    content_hash: Mapped[str] = mapped_column(String(64))
    hash8: Mapped[str] = mapped_column(String(8))
    gmail_message_id: Mapped[str | None] = mapped_column(String(64))
    gmail_thread_id: Mapped[str | None] = mapped_column(String(64), index=True)
    tool_message_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # open | superseded | approved_held | sent | skipped | revise | expired | error
    status: Mapped[str] = mapped_column(String(16), index=True)
    decision_message_id: Mapped[str | None] = mapped_column(String(64))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
    result: Mapped[str | None] = mapped_column(Text)
    seen_message_ids_json: Mapped[str] = mapped_column(Text, default="[]")


class ManualOutreach(Base):
    """Outreach the owner did by hand: a LinkedIn message, an X DM sent outside the tool, or an
    email from their own client. Shown in the company timeline and the stats; `channel="email"`
    also counts toward the daily email cap on the day it happened (queue.sent_today)."""

    __tablename__ = "manual_outreach"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[str | None] = mapped_column(ForeignKey("companies.id"), index=True)
    company_name: Mapped[str] = mapped_column(Text)
    person: Mapped[str] = mapped_column(Text)
    channel: Mapped[str] = mapped_column(String(16))  # linkedin | x | email
    happened_on: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str | None] = mapped_column(String(24))
    outcome_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---------------------------------------------------------------- applications (decision 032)


class Application(Base):
    """One application to one opportunity. The tool prepares it; the owner approves it and clicks
    Submit. State machine: core/states.py APPLICATION."""

    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("opportunities.id"), unique=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    portal_url: Mapped[str | None] = mapped_column(Text)
    portal_kind: Mapped[str] = mapped_column(String(16))  # sources.portal_kind(url)
    variant_id: Mapped[str | None] = mapped_column(String(64))
    outreach_id: Mapped[int | None] = mapped_column(ForeignKey("outreach.id"))
    notes_json: Mapped[str] = mapped_column(Text, default="[]")  # what could not be prepared
    resume_path: Mapped[str | None] = mapped_column(Text)  # the exact PDF the owner approved
    resume_sha256: Mapped[str | None] = mapped_column(String(64))
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    interview_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ApplicationAnswer(Base):
    """One question of an application form. `kind`: fact (copied from the owner's profile),
    written (from confirmed claims), sensitive (only the owner answers), unknown (no data)."""

    __tablename__ = "application_answers"
    __table_args__ = (UniqueConstraint("application_id", "question"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), index=True)
    question: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16))
    required: Mapped[bool] = mapped_column(Boolean, default=False)
    options_json: Mapped[str] = mapped_column(Text, default="[]")
    answer: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(Text)  # where the answer comes from
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ApplicationEvent(Base):
    """An email about an application, or something the owner recorded. `application_id` is empty
    while the tool cannot tell which application the email is about. Never the email's body."""

    __tablename__ = "application_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id"), index=True)
    kind: Mapped[str] = mapped_column(String(24))  # apply/mail.py KINDS
    gmail_message_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    gmail_thread_id: Mapped[str | None] = mapped_column(String(64))
    sender: Mapped[str | None] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)  # the words that decided the kind
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
