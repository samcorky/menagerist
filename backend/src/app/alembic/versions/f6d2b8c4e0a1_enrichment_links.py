"""enrichment links

Records which outside record an item was matched to, with a hash per field as last
applied, so an item can be enriched again from the same record.

Revision ID: f6d2b8c4e0a1
Revises: e5c1a7b3d9f2
Create Date: 2026-11-30 14:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "f6d2b8c4e0a1"
down_revision: str | None = "e5c1a7b3d9f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TIMESTAMP = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "enrichment_links",
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("external_id", sa.String(), nullable=False),
        sa.Column(
            "fields",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("fetched_at", _TIMESTAMP, nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.Column("updated_at", _TIMESTAMP, nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_enrichment_links_owner_item_provider",
        "enrichment_links",
        ["owner_id", "item_id", "provider"],
        unique=True,
    )
    op.create_index(
        "ix_enrichment_links_owner_provider_external_id",
        "enrichment_links",
        ["owner_id", "provider", "external_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_enrichment_links_owner_provider_external_id", table_name="enrichment_links"
    )
    op.drop_index(
        "uq_enrichment_links_owner_item_provider", table_name="enrichment_links"
    )
    op.drop_table("enrichment_links")
