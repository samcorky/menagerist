"""enrichment link kept record

An item's link to a source record keeps the record as the source last gave it, with
when it was asked, so what the source knows can be shown without asking it. Every
existing link starts with none; the next read fills it in.

Revision ID: f3a8c2e6b1d4
Revises: e7c3a1f9b5d2
Create Date: 2026-12-28 21:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "f3a8c2e6b1d4"
down_revision: str | None = "e7c3a1f9b5d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the kept record and its read time, unset, and find old ones by source."""
    op.add_column(
        "enrichment_links",
        sa.Column("kept", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "enrichment_links",
        sa.Column("kept_read_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_enrichment_links_provider_kept_read_at",
        "enrichment_links",
        ["provider", "kept_read_at"],
        postgresql_where=sa.text("kept_read_at IS NOT NULL"),
    )


def downgrade() -> None:
    """Drop them."""
    op.drop_index(
        "ix_enrichment_links_provider_kept_read_at", table_name="enrichment_links"
    )
    op.drop_column("enrichment_links", "kept_read_at")
    op.drop_column("enrichment_links", "kept")
