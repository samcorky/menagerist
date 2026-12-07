"""enrichment link image

An item's link to a source record remembers the source's reference to a picture of the
record, so a card can show it without asking the source.

Revision ID: d1f7b3a9c5e2
Revises: c9e5a1d7b3f4
Create Date: 2026-12-07 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d1f7b3a9c5e2"
down_revision: str | None = "c9e5a1d7b3f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("enrichment_links", sa.Column("image", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("enrichment_links", "image")
