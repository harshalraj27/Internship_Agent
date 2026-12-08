"""Phase 3: contacts, outreach, email_drafts, approvals, email_events.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "contacts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("email", sa.String(254), nullable=True, unique=True),
        sa.Column("role", sa.Text(), nullable=True),
        sa.Column("company_id", sa.String(64), sa.ForeignKey("companies.id"), nullable=True),
        sa.Column("company_name", sa.Text(), nullable=False),
        sa.Column("greet_as", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("found_on", sa.String(10), nullable=True),
        sa.Column("relevance_note", sa.Text(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", TS, nullable=False),
    )
    op.create_index("ix_contacts_company_id", "contacts", ["company_id"])

    op.create_table(
        "outreach",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("opportunity_id", sa.Integer(), sa.ForeignKey("opportunities.id"), nullable=True),
        sa.Column("company_id", sa.String(64), sa.ForeignKey("companies.id"), nullable=True),
        sa.Column("company_name", sa.Text(), nullable=False),
        sa.Column("contact_id", sa.Integer(), sa.ForeignKey("contacts.id"), nullable=False),
        sa.Column("parent_id", sa.Integer(), sa.ForeignKey("outreach.id"), nullable=True),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("variant_id", sa.String(64), nullable=True),
        sa.Column("batch_id", sa.String(32), nullable=True),
        sa.Column("task_id", sa.String(64), nullable=True),
        sa.Column("compose_attempts", sa.Integer(), nullable=False),
        sa.Column("last_errors_json", sa.Text(), nullable=True),
        sa.Column("cooldown_override", sa.Text(), nullable=True),
        sa.Column("gmail_message_id", sa.String(64), nullable=True),
        sa.Column("gmail_thread_id", sa.String(64), nullable=True),
        sa.Column("send_attempted_at", TS, nullable=True),
        sa.Column("sent_at", TS, nullable=True),
        sa.Column("replied_at", TS, nullable=True),
        sa.Column("last_synced_at", TS, nullable=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.UniqueConstraint("opportunity_id", "contact_id", "kind"),
    )
    for col in ("opportunity_id", "company_id", "contact_id", "status", "gmail_thread_id"):
        op.create_index(f"ix_outreach_{col}", "outreach", [col])
    # SQLite UNIQUE treats NULLs as distinct, so speculative and follow-up rows need partial
    # indexes: one speculative email per (company, contact); one follow-up per parent.
    op.create_index(
        "uq_outreach_company_contact_kind",
        "outreach",
        ["company_id", "contact_id", "kind"],
        unique=True,
        sqlite_where=sa.text("opportunity_id IS NULL AND parent_id IS NULL"),
    )
    op.create_index(
        "uq_outreach_followup",
        "outreach",
        ["parent_id"],
        unique=True,
        sqlite_where=sa.text("parent_id IS NOT NULL"),
    )

    op.create_table(
        "email_drafts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("outreach_id", sa.Integer(), sa.ForeignKey("outreach.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("sentences_json", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("errors_json", sa.Text(), nullable=False),
        sa.Column("override_reason", sa.Text(), nullable=True),
        sa.Column("attachment_path", sa.Text(), nullable=True),
        sa.Column("attachment_name", sa.Text(), nullable=True),
        sa.Column("attachment_sha256", sa.String(64), nullable=True),
        sa.Column("gmail_draft_id", sa.String(64), nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=True),
        sa.Column("created_at", TS, nullable=False),
        sa.UniqueConstraint("outreach_id", "version"),
    )
    op.create_index("ix_email_drafts_outreach_id", "email_drafts", ["outreach_id"])

    op.create_table(
        "approvals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("outreach_id", sa.Integer(), sa.ForeignKey("outreach.id"), nullable=False),
        sa.Column("draft_id", sa.Integer(), sa.ForeignKey("email_drafts.id"), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("approved_at", TS, nullable=False),
        sa.Column("consumed_at", TS, nullable=True),
        sa.Column("result", sa.String(24), nullable=True),
    )
    op.create_index("ix_approvals_outreach_id", "approvals", ["outreach_id"])

    op.create_table(
        "email_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("outreach_id", sa.Integer(), sa.ForeignKey("outreach.id"), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("gmail_message_id", sa.String(64), nullable=True, unique=True),
        sa.Column("details_json", sa.Text(), nullable=True),
        sa.Column("at", TS, nullable=False),
    )
    op.create_index("ix_email_events_outreach_id", "email_events", ["outreach_id"])


def downgrade() -> None:
    for t in ("email_events", "approvals", "email_drafts", "outreach", "contacts"):
        op.drop_table(t)
