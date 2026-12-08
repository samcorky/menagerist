"""type settings

An item type's display and behaviour choices (whether its cards show a source's
picture,
whether its page shows connections first, how its cards show a picture) leave
`attributes_schema`, which describes only its fields, for a `settings` column.

Revision ID: a3d9f1c7e5b2
Revises: d1f7b3a9c5e2
Create Date: 2026-12-08 04:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a3d9f1c7e5b2"
down_revision: str | None = "d1f7b3a9c5e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KEYS = "'source_picture', 'connections_first', 'card_fit', 'card_style'"


def upgrade() -> None:
    op.add_column(
        "node_types",
        sa.Column(
            "settings",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    # Move each choice out of the schema's `x-menagerist` block.
    op.execute(
        f"""
        UPDATE node_types SET
            settings = COALESCE(
                (
                    SELECT jsonb_object_agg(k, v)
                    FROM jsonb_each(attributes_schema -> 'x-menagerist') AS e(k, v)
                    WHERE k IN ({_KEYS})
                ),
                '{{}}'::jsonb
            ),
            attributes_schema = jsonb_set(
                attributes_schema,
                '{{x-menagerist}}',
                (attributes_schema -> 'x-menagerist') - ARRAY[{_KEYS}]
            )
        WHERE jsonb_typeof(attributes_schema -> 'x-menagerist') = 'object'
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE node_types SET attributes_schema = jsonb_set(
            attributes_schema,
            '{x-menagerist}',
            (attributes_schema -> 'x-menagerist') || settings
        )
        WHERE settings <> '{}'::jsonb
          AND jsonb_typeof(attributes_schema -> 'x-menagerist') = 'object'
        """
    )
    op.drop_column("node_types", "settings")
