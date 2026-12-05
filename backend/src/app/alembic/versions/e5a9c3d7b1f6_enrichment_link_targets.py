"""enrichment link targets

Each match keeps which item field each applied source field went to, so the item can
say what each source gave it. Existing matches have none until applied again.

Revision ID: e5a9c3d7b1f6
Revises: d4f8b2c6a0e5
Create Date: 2026-12-05 22:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "e5a9c3d7b1f6"
down_revision: str | None = "d4f8b2c6a0e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "enrichment_links",
        sa.Column("targets", postgresql.JSONB(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("enrichment_links", "targets")
