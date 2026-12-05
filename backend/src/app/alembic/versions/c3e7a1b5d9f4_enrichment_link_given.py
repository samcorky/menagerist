"""enrichment link given entries

Each match remembers, by list field, the digest of every entry its source has given,
so one the person removed is not added again. Existing matches have given nothing.

Revision ID: c3e7a1b5d9f4
Revises: b2d6f0a4c8e3
Create Date: 2026-12-05 11:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c3e7a1b5d9f4"
down_revision: str | None = "b2d6f0a4c8e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "enrichment_links",
        sa.Column("given", postgresql.JSONB(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("enrichment_links", "given")
