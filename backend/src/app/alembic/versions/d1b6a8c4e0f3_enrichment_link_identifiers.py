"""keep the ids other sources share on each enrichment link

A link keeps its record's identifiers (`imdb:tt0133093`, `wikidata:Q83495`,
`isbn:9780441172719`) so the same thing at another source can be recognised. A GIN
index answers "which links share any of these" in one read. Links made before have
none until their record is fetched again.

Revision ID: d1b6a8c4e0f3
Revises: c0a5f7b3d9e2
Create Date: 2026-12-02 19:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d1b6a8c4e0f3"
down_revision: str | None = "c0a5f7b3d9e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "enrichment_links",
        sa.Column(
            "identifiers",
            postgresql.ARRAY(sa.String()),
            nullable=False,
            server_default="{}",
        ),
    )
    op.create_index(
        "ix_enrichment_links_identifiers",
        "enrichment_links",
        ["identifiers"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_enrichment_links_identifiers", table_name="enrichment_links")
    op.drop_column("enrichment_links", "identifiers")
