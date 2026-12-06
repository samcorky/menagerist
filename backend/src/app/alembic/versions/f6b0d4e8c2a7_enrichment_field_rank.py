"""enrichment type source field rank

A source can rank itself ahead of the others for the fields it names, so each field
takes its value from the source a person prefers for it. Existing sources rank none.

Revision ID: f6b0d4e8c2a7
Revises: e5a9c3d7b1f6
Create Date: 2026-12-06 14:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "f6b0d4e8c2a7"
down_revision: str | None = "e5a9c3d7b1f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "enrichment_type_sources",
        sa.Column(
            "field_rank", postgresql.JSONB(), nullable=False, server_default="{}"
        ),
    )


def downgrade() -> None:
    op.drop_column("enrichment_type_sources", "field_rank")
