"""saved mappings

A CSV import's column mapping that a person kept by name, to use again.

Revision ID: d5e1a9c7f3b2
Revises: a4d7f1b8c3e5
Create Date: 2026-12-27 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d5e1a9c7f3b2"
down_revision: str | None = "a4d7f1b8c3e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the table, with a name unique per person and item type, ignoring case."""
    op.create_table(
        "saved_mappings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("item_type", sa.String(), nullable=False),
        sa.Column("settings", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_saved_mappings_owner_id_id", "saved_mappings", ["owner_id", "id"]
    )
    op.create_index(
        "uq_saved_mappings_owner_type_name",
        "saved_mappings",
        ["owner_id", "item_type", sa.text("lower(name)")],
        unique=True,
    )


def downgrade() -> None:
    """Drop the table and every saved mapping."""
    op.drop_table("saved_mappings")
