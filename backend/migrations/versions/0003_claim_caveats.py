"""claim_caveats: owner-marked caveat claims and the result claims they qualify.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "claim_caveats",
        sa.Column("caveat_id", sa.String(length=64), nullable=False),
        sa.Column("target_id", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["caveat_id"], ["claims.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_id"], ["claims.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("caveat_id", "target_id"),
    )
    with op.batch_alter_table("claim_caveats", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_claim_caveats_target_id"), ["target_id"])


def downgrade() -> None:
    with op.batch_alter_table("claim_caveats", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_claim_caveats_target_id"))
    op.drop_table("claim_caveats")
