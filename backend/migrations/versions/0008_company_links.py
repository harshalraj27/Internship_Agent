"""Phase 4: founders' and company links of discovered companies ("Needs a contact" list).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("discovered_companies", sa.Column("links_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("discovered_companies") as b:
        b.drop_column("links_json")