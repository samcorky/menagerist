"""remove enrichment rows left behind by purged items and types

An item or item type that was purged before its enrichment rows were purged with it
left a link or a source with nothing to point at. Items and types in Recently deleted
still exist, so their rows stay.

Revision ID: b9f4e6a2c8d1
Revises: a7e3c9d1b5f0
Create Date: 2026-11-30 22:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b9f4e6a2c8d1"
down_revision: str | None = "a7e3c9d1b5f0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            DELETE FROM enrichment_links AS link
            WHERE NOT EXISTS (SELECT 1 FROM nodes WHERE nodes.id = link.item_id)
            """
        )
    )
    op.execute(
        sa.text(
            """
            DELETE FROM enrichment_type_sources AS source
            WHERE NOT EXISTS (
                SELECT 1 FROM node_types WHERE node_types.id = source.type_id
            )
            """
        )
    )


def downgrade() -> None:
    """Nothing to restore: the rows pointed at nothing."""
