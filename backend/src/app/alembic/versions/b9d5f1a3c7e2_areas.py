"""named areas

A person's saved outlines, to search inside.

Revision ID: b9d5f1a3c7e2
Revises: a7c3e9f1b5d2
Create Date: 2026-12-13 16:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b9d5f1a3c7e2"
down_revision: str | None = "a7c3e9f1b5d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "areas",
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("outline", postgresql.JSONB(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_areas_owner_id", "areas", ["owner_id"])


def downgrade() -> None:
    op.drop_index("ix_areas_owner_id", table_name="areas")
    op.drop_table("areas")
