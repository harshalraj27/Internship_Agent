"""Step 2 of the dashboard work: outreach the owner did by hand (LinkedIn, X, own email), why an
email was skipped, and the outcome of a reply.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-13
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "manual_outreach",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.String(), sa.ForeignKey("companies.id"), nullable=True, index=True),
        sa.Column("company_name", sa.Text(), nullable=False),
        sa.Column("person", sa.Text(), nullable=False),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("happened_on", sa.Date(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("outcome", sa.String(24), nullable=True),
        sa.Column("outcome_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    with op.batch_alter_table("outreach") as b:
        b.add_column(sa.Column("skip_reason", sa.String(32), nullable=True))
        b.add_column(sa.Column("reply_outcome", sa.String(24), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("outreach") as b:
        b.drop_column("reply_outcome")
        b.drop_column("skip_reason")
    op.drop_table("manual_outreach")
