"""saved views

A map or connections map a person set up in Explore and kept by name.

Revision ID: a4d7f1b8c3e5
Revises: e2a7c4f9b6d1
Create Date: 2026-12-26 11:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a4d7f1b8c3e5"
down_revision: str | None = "e2a7c4f9b6d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the table, with a slug unique among a person's live views."""
    op.create_table(
        "saved_views",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("slug", sa.String(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("setup", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_saved_views_deleted_at", "saved_views", ["deleted_at"])
    op.create_index("ix_saved_views_owner_id", "saved_views", ["owner_id", "id"])
    op.create_index(
        "uq_saved_views_slug_live",
        "saved_views",
        ["owner_id", "slug"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def downgrade() -> None:
    """Drop the table and every saved view."""
    op.drop_table("saved_views")
