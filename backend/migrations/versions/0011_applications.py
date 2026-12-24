"""Decision 032: dates on opportunities (posted, deadline, changed, reposted), and the application
CRM: one application per opportunity, its answers, and what happened to it. Additive only: code
from before this revision keeps working on the migrated database.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-23
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

DATES = (
    ("posted_on", sa.Date()),
    ("deadline", sa.Date()),
    ("deadline_quote", sa.Text()),
    ("changed_at", sa.DateTime(timezone=True)),
    ("reposted_at", sa.DateTime(timezone=True)),
)


def upgrade() -> None:
    for name, kind in DATES:
        op.add_column("opportunities", sa.Column(name, kind, nullable=True))
    op.create_table(
        "applications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("opportunity_id", sa.Integer(), sa.ForeignKey("opportunities.id"),
                  nullable=False, unique=True),
        sa.Column("status", sa.String(16), nullable=False, index=True),
        sa.Column("portal_url", sa.Text(), nullable=True),
        sa.Column("portal_kind", sa.String(16), nullable=False),
        sa.Column("variant_id", sa.String(64), nullable=True),
        sa.Column("outreach_id", sa.Integer(), sa.ForeignKey("outreach.id"), nullable=True),
        sa.Column("notes_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("resume_path", sa.Text(), nullable=True),
        sa.Column("resume_sha256", sa.String(64), nullable=True),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("interview_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )  # fmt: skip
    op.create_table(
        "application_answers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("application_id", sa.Integer(), sa.ForeignKey("applications.id"),
                  nullable=False, index=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("options_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("source", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("application_id", "question"),
    )  # fmt: skip
    op.create_table(
        "application_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("application_id", sa.Integer(), sa.ForeignKey("applications.id"),
                  nullable=True, index=True),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("gmail_message_id", sa.String(64), nullable=True, unique=True),
        sa.Column("gmail_thread_id", sa.String(64), nullable=True),
        sa.Column("sender", sa.Text(), nullable=True),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("application_events")
    op.drop_table("application_answers")
    op.drop_table("applications")
    for name, _ in reversed(DATES):
        op.drop_column("opportunities", name)
