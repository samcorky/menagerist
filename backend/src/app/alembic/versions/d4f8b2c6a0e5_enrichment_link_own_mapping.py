"""enrichment link own mapping

Each match keeps where its source's fields go among the item's own fields, which the
type's sources cannot hold. Existing matches have none.

Revision ID: d4f8b2c6a0e5
Revises: c3e7a1b5d9f4
Create Date: 2026-12-05 16:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d4f8b2c6a0e5"
down_revision: str | None = "c3e7a1b5d9f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "enrichment_links",
        sa.Column(
            "own_mapping", postgresql.JSONB(), nullable=False, server_default="{}"
        ),
    )


def downgrade() -> None:
    op.drop_column("enrichment_links", "own_mapping")
