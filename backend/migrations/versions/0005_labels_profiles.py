"""Phase 2 follow-ups: jd_labels (owner labels for eval), company_profiles (size/stage).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "jd_labels",
        sa.Column("opportunity_id", sa.Integer(), nullable=False),
        sa.Column("relevance", sa.String(length=16), nullable=True),
        sa.Column("eligibility_correct", sa.Boolean(), nullable=True),
        sa.Column("verdict_at_label", sa.String(length=16), nullable=True),
        sa.Column("rules_version_at_label", sa.String(length=16), nullable=True),
        sa.Column("score_at_label", sa.Float(), nullable=True),
        sa.Column("labelled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["opportunity_id"], ["opportunities.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("opportunity_id"),
    )
    op.create_table(
        "company_profiles",
        sa.Column("company_id", sa.String(length=64), nullable=False),
        sa.Column("employees", sa.Integer(), nullable=True),
        sa.Column("employees_url", sa.Text(), nullable=True),
        sa.Column("employees_quote", sa.Text(), nullable=True),
        sa.Column("stage", sa.String(length=16), nullable=True),
        sa.Column("stage_url", sa.Text(), nullable=True),
        sa.Column("stage_quote", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("proposed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.PrimaryKeyConstraint("company_id"),
    )


def downgrade() -> None:
    op.drop_table("company_profiles")
    op.drop_table("jd_labels")
