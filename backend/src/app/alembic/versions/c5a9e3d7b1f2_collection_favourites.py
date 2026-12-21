"""collection_favourites

One row per user and collection, so each person keeps their own favourites, as
`node_favourites` does for items.

Revision ID: c5a9e3d7b1f2
Revises: b4f8c2a6d0e9
Create Date: 2026-12-22 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c5a9e3d7b1f2"
down_revision: str | None = "b4f8c2a6d0e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create `collection_favourites`."""
    op.create_table(
        "collection_favourites",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("collection_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["collection_id"], ["collections.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", "collection_id"),
    )
    op.create_index(
        op.f("ix_collection_favourites_collection_id"),
        "collection_favourites",
        ["collection_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop `collection_favourites`."""
    op.drop_index(
        op.f("ix_collection_favourites_collection_id"),
        table_name="collection_favourites",
    )
    op.drop_table("collection_favourites")
