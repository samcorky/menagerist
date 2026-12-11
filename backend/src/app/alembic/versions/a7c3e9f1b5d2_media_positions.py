"""media asset positions

Where a stored picture says it was taken, kept beside it so pictures can be placed on a
map without opening each file. Existing pictures have none until they are read once with
`media backfill-positions`.

Revision ID: a7c3e9f1b5d2
Revises: c8d4f0b2e6a9
Create Date: 2026-12-11 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7c3e9f1b5d2"
down_revision: str | None = "c8d4f0b2e6a9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("media_assets", sa.Column("position_lat", sa.Float(), nullable=True))
    op.add_column("media_assets", sa.Column("position_lon", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("media_assets", "position_lon")
    op.drop_column("media_assets", "position_lat")
