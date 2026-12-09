"""Phase 4: discovery, contact evidence, X posts, daily runs, approval-request emails.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    # Plain ADD COLUMN (SQLite supports it); batch mode would rebuild `outreach` and could drop
    # its partial unique indexes.
    op.add_column("companies", sa.Column("origin", sa.String(16), nullable=False,
                                         server_default="owner"))  # fmt: skip
    op.add_column("contacts", sa.Column("origin", sa.String(16), nullable=False,
                                        server_default="owner"))  # fmt: skip
    op.add_column("contacts", sa.Column("priority", sa.Integer(), nullable=False,
                                        server_default="50"))  # fmt: skip
    op.add_column("outreach", sa.Column("owner_notes", sa.Text(), nullable=True))
    op.add_column("outreach", sa.Column("dm_copied_at", TS, nullable=True))
    op.add_column("company_targets", sa.Column("eligibility_reason", sa.Text(), nullable=True))

    op.create_table(
        "discovered_companies",
        sa.Column("company_id", sa.String(64), sa.ForeignKey("companies.id"), primary_key=True),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("yc_slug", sa.String(128), nullable=True),
        sa.Column("yc_batch", sa.String(32), nullable=True),
        sa.Column("team_size", sa.Integer(), nullable=True),
        sa.Column("locations", sa.Text(), nullable=True),
        sa.Column("location_bucket", sa.String(16), nullable=False),
        sa.Column("one_liner", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("website", sa.Text(), nullable=True),
        sa.Column("yc_page", sa.Text(), nullable=True),
        sa.Column("is_hiring", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("probe_json", sa.Text(), nullable=True),
        sa.Column("hidden", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("first_seen_at", TS, nullable=False),
        sa.Column("last_seen_at", TS, nullable=False),
    )
    op.create_index("ix_discovered_companies_yc_slug", "discovered_companies", ["yc_slug"])

    op.create_table(
        "discovery_fetches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("fetched_at", TS, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=True),
        sa.Column("snapshot_path", sa.Text(), nullable=True),
        sa.Column("item_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=True),
    )

    op.create_table(
        "hn_posts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("thread_id", sa.Integer(), nullable=False),
        sa.Column("month", sa.String(7), nullable=False),
        sa.Column("posted_at", TS, nullable=True),
        sa.Column("company_name", sa.Text(), nullable=True),
        sa.Column("company_id", sa.String(64), sa.ForeignKey("companies.id"), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("header", sa.Text(), nullable=True),
        sa.Column("intern", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("remote", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("onsite", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("india", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("location_bucket", sa.String(16), nullable=True),
        sa.Column("fetched_at", TS, nullable=False),
    )
    op.create_index("ix_hn_posts_thread_id", "hn_posts", ["thread_id"])
    op.create_index("ix_hn_posts_company_id", "hn_posts", ["company_id"])

    op.create_table(
        "contact_evidence",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("contact_id", sa.Integer(), sa.ForeignKey("contacts.id"), nullable=False),
        sa.Column("source_kind", sa.String(16), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("page_id", sa.Integer(), sa.ForeignKey("company_pages.id"), nullable=True),
        sa.Column("hn_post_id", sa.Integer(), sa.ForeignKey("hn_posts.id"), nullable=True),
        sa.Column("fetched_at", TS, nullable=False),
    )
    op.create_index("ix_contact_evidence_contact_id", "contact_evidence", ["contact_id"])

    op.create_table(
        "x_posts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("url", sa.Text(), nullable=False, unique=True),
        sa.Column("handle", sa.String(64), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("posted_on", sa.String(10), nullable=True),
        sa.Column("classified_as", sa.String(16), nullable=False),
        sa.Column("opportunity_id", sa.Integer(), sa.ForeignKey("opportunities.id"),
                  nullable=True),  # fmt: skip
        sa.Column("company_id", sa.String(64), sa.ForeignKey("companies.id"), nullable=True),
        sa.Column("contact_id", sa.Integer(), sa.ForeignKey("contacts.id"), nullable=True),
        sa.Column("added_at", TS, nullable=False),
    )

    op.create_table(
        "daily_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_date", sa.String(10), nullable=False, unique=True),
        sa.Column("started_at", TS, nullable=False),
        sa.Column("finished_at", TS, nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("summary_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("batch_id", sa.String(32), nullable=True),
    )

    op.create_table(
        "approval_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("outreach_id", sa.Integer(), sa.ForeignKey("outreach.id"), nullable=False),
        sa.Column("draft_id", sa.Integer(), sa.ForeignKey("email_drafts.id"), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("hash8", sa.String(8), nullable=False),
        sa.Column("gmail_message_id", sa.String(64), nullable=True),
        sa.Column("gmail_thread_id", sa.String(64), nullable=True),
        sa.Column("tool_message_ids_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("sent_at", TS, nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("decision_message_id", sa.String(64), nullable=True),
        sa.Column("decided_at", TS, nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("result", sa.Text(), nullable=True),
        sa.Column("seen_message_ids_json", sa.Text(), nullable=False, server_default="[]"),
    )
    op.create_index("ix_approval_requests_outreach_id", "approval_requests", ["outreach_id"])
    op.create_index("ix_approval_requests_gmail_thread_id", "approval_requests",
                    ["gmail_thread_id"])  # fmt: skip
    op.create_index("ix_approval_requests_status", "approval_requests", ["status"])


def downgrade() -> None:
    for t in ("approval_requests", "daily_runs", "x_posts", "contact_evidence", "hn_posts",
              "discovery_fetches", "discovered_companies"):  # fmt: skip
        op.drop_table(t)
    with op.batch_alter_table("company_targets") as b:
        b.drop_column("eligibility_reason")
    with op.batch_alter_table("outreach") as b:
        b.drop_column("dm_copied_at")
        b.drop_column("owner_notes")
    with op.batch_alter_table("contacts") as b:
        b.drop_column("priority")
        b.drop_column("origin")
    with op.batch_alter_table("companies") as b:
        b.drop_column("origin")
