"""duration settings

The administrator's time settings are written with their unit, such as `24 h`, and the
unit is no longer part of their name: `backup.user_export_ttl_hours` is now
`backup.user_export_ttl` and `enrichment_<source>.cache_hours` is
`enrichment_<source>.cache_ttl`. A stored number becomes that many hours.

Revision ID: b4e8d2f6a0c7
Revises: d3b6c9e2f5a8
Create Date: 2026-12-24 18:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b4e8d2f6a0c7"
down_revision: str | None = "d3b6c9e2f5a8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = r"^(backup\.user_export_ttl_hours|enrichment_[a-z0-9_]+\.cache_hours)$"
_NEW = r"^(backup\.user_export_ttl|enrichment_[a-z0-9_]+\.cache_ttl)$"


def upgrade() -> None:
    op.execute(
        f"""
        UPDATE setting_values
        SET key = CASE WHEN key = 'backup.user_export_ttl_hours'
                       THEN 'backup.user_export_ttl'
                       ELSE regexp_replace(key, 'cache_hours$', 'cache_ttl') END,
            value = to_jsonb((value #>> '{{}}') || ' h')
        WHERE key ~ '{_OLD}' AND jsonb_typeof(value) = 'number'
        """
    )
    # Anything else under an old key cannot be read as a time, so it would only linger.
    op.execute(f"DELETE FROM setting_values WHERE key ~ '{_OLD}'")


def downgrade() -> None:
    op.execute(
        f"""
        UPDATE setting_values
        SET key = CASE WHEN key = 'backup.user_export_ttl'
                       THEN 'backup.user_export_ttl_hours'
                       ELSE regexp_replace(key, 'cache_ttl$', 'cache_hours') END,
            value = to_jsonb(ceil(
                split_part(value #>> '{{}}', ' ', 1)::numeric * CASE
                    split_part(value #>> '{{}}', ' ', 2)
                    WHEN 's' THEN 1 WHEN 'min' THEN 60
                    WHEN 'h' THEN 3600 ELSE 86400 END / 3600)::int)
        WHERE key ~ '{_NEW}' AND jsonb_typeof(value) = 'string'
        """
    )
