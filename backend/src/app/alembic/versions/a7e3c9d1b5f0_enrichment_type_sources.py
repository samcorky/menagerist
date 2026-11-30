"""enrichment type sources

Records which outside sources an item type is enriched from, the kind of record each
searches, and the field mapping.

Revision ID: a7e3c9d1b5f0
Revises: f6d2b8c4e0a1
Create Date: 2026-11-30 16:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a7e3c9d1b5f0"
down_revision: str | None = "f6d2b8c4e0a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TIMESTAMP = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "enrichment_type_sources",
        sa.Column("type_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column(
            "mapping",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.Column("updated_at", _TIMESTAMP, nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_enrichment_type_sources_owner_type_provider",
        "enrichment_type_sources",
        ["owner_id", "type_id", "provider"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_enrichment_type_sources_owner_type_provider",
        table_name="enrichment_type_sources",
    )
    op.drop_table("enrichment_type_sources")
