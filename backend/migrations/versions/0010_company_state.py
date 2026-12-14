"""Decision 028: owner state per company that is not in companies.yaml: the alumni tick (set by
hand only; the tool never looks for alumni) and snooze (until a date, optionally pausing due
follow-ups; used from dashboard step 10). A separate table because `companies` mirrors the YAML.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-14
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "company_state",
        sa.Column("company_id", sa.String(64), sa.ForeignKey("companies.id"), primary_key=True),
        sa.Column("alumni", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("alumni_note", sa.Text(), nullable=True),
        sa.Column("snoozed_until", sa.Date(), nullable=True),
        sa.Column("snooze_followups", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("snooze_reason", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("company_state")
