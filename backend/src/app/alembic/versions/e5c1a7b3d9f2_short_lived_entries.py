"""short_lived_entries

The shared store for values that expire (cached replies, counters, last outcomes). It
is unlogged: a crash empties it, which is safe because nothing in it is a source of
truth.

Revision ID: e5c1a7b3d9f2
Revises: d4b8f2a6c0e3
Create Date: 2026-11-30 13:20:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "e5c1a7b3d9f2"
down_revision: str | None = "d4b8f2a6c0e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "short_lived_entries",
        sa.Column("namespace", sa.String(length=200), nullable=False),
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("namespace", "key"),
        prefixes=["UNLOGGED"],
    )
    op.create_index(
        "ix_short_lived_entries_expires_at", "short_lived_entries", ["expires_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_short_lived_entries_expires_at", table_name="short_lived_entries")
    op.drop_table("short_lived_entries")
