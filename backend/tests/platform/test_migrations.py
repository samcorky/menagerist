import json
import uuid
from typing import TYPE_CHECKING

import pytest
import sqlalchemy
from pytest_alembic.tests import (
    test_model_definitions_match_ddl,  # noqa: F401
    test_single_head_revision,  # noqa: F401
    test_up_down_consistency,  # noqa: F401
    test_upgrade,  # noqa: F401
)

from app.platform.alembic_runner import build_config

if TYPE_CHECKING:
    from collections.abc import Iterator

    from alembic.config import Config
    from pytest_alembic.runner import MigrationContext

pytestmark = pytest.mark.integration


@pytest.fixture
def alembic_config(postgres_url: str) -> Config:
    """Alembic config pointed at the same migrated testcontainers database."""
    del postgres_url  # ordering dependency only - ensures DATABASE_URL is set first
    return build_config()


@pytest.fixture
def alembic_engine(postgres_sync_url: str) -> Iterator[sqlalchemy.Engine]:
    """A sync engine over the testcontainers database - pytest-alembic runs sync."""
    engine = sqlalchemy.create_engine(postgres_sync_url)
    try:
        yield engine
    finally:
        engine.dispose()


_BEFORE_FAVOURITES = "e6f7a8b9c0d1"
_ALICE = uuid.UUID(int=301)
_BOB = uuid.UUID(int=302)


def test_favourites_move_to_their_owner_and_back(
    alembic_runner: MigrationContext, alembic_engine: sqlalchemy.Engine
) -> None:
    """Upgrading gives a flagged item's star to its owner; downgrading undoes it."""
    starred, plain, ownerless = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    insert = sqlalchemy.text(
        """
        INSERT INTO nodes (id, owner_id, name, attributes, favourite, tags,
                           created_at, updated_at)
        VALUES (:id, :owner, :name, '{}', :favourite, '[]', now(), now())
        """
    )
    alembic_runner.migrate_down_to(_BEFORE_FAVOURITES)
    try:
        with alembic_engine.begin() as connection:
            for node_id, owner, favourite in (
                (starred, _ALICE, True),
                (plain, _BOB, False),
                (ownerless, None, True),
            ):
                connection.execute(
                    insert,
                    {
                        "id": node_id,
                        "owner": owner,
                        "name": str(node_id),
                        "favourite": favourite,
                    },
                )

        alembic_runner.migrate_up_one()

        with alembic_engine.connect() as connection:
            rows = connection.execute(
                sqlalchemy.text("SELECT user_id, node_id FROM node_favourites")
            ).all()
            columns = {
                column["name"]
                for column in sqlalchemy.inspect(connection).get_columns("nodes")
            }
        assert [(row.user_id, row.node_id) for row in rows] == [(_ALICE, starred)]
        assert "favourite" not in columns

        alembic_runner.migrate_down_one()

        with alembic_engine.connect() as connection:
            flags = {
                row.id: row.favourite
                for row in connection.execute(
                    sqlalchemy.text("SELECT id, favourite FROM nodes")
                )
            }
        assert flags == {starred: True, plain: False, ownerless: False}
    finally:
        alembic_runner.migrate_down_to(_BEFORE_FAVOURITES)
        with alembic_engine.begin() as connection:
            connection.execute(sqlalchemy.text("DELETE FROM nodes"))
        alembic_runner.migrate_up_to("heads")


_BEFORE_ENRICHMENT_ORPHANS = "a7e3c9d1b5f0"


def test_enrichment_rows_with_nothing_to_point_at_are_removed(
    alembic_runner: MigrationContext, alembic_engine: sqlalchemy.Engine
) -> None:
    """Links and sources of purged items and types go; those of kept ones stay."""
    item, gone_item, node_type, gone_type = (uuid.uuid4() for _ in range(4))
    link = sqlalchemy.text(
        """
        INSERT INTO enrichment_links (id, owner_id, item_id, provider, kind,
                                      external_id, fields, fetched_at,
                                      created_at, updated_at)
        VALUES (:id, :owner, :item, 'open_library', 'book', 'OL1W', '{}',
                now(), now(), now())
        """
    )
    source = sqlalchemy.text(
        """
        INSERT INTO enrichment_type_sources (id, owner_id, type_id, provider,
                                             kind, mapping, created_at, updated_at)
        VALUES (:id, :owner, :type, 'open_library', 'book', '{}', now(), now())
        """
    )
    alembic_runner.migrate_down_to(_BEFORE_ENRICHMENT_ORPHANS)
    try:
        with alembic_engine.begin() as connection:
            connection.execute(
                sqlalchemy.text(
                    """
                    INSERT INTO nodes (id, owner_id, name, attributes, tags,
                                       created_at, updated_at)
                    VALUES (:id, :owner, 'Kept', '{}', '[]', now(), now())
                    """
                ),
                {"id": item, "owner": _ALICE},
            )
            connection.execute(
                sqlalchemy.text(
                    """
                    INSERT INTO node_types (id, owner_id, slug, label,
                                            created_at, updated_at)
                    VALUES (:id, :owner, 'kept', 'Kept', now(), now())
                    """
                ),
                {"id": node_type, "owner": _ALICE},
            )
            for item_id in (item, gone_item):
                connection.execute(
                    link, {"id": uuid.uuid4(), "owner": _ALICE, "item": item_id}
                )
            for type_id in (node_type, gone_type):
                connection.execute(
                    source, {"id": uuid.uuid4(), "owner": _ALICE, "type": type_id}
                )

        alembic_runner.migrate_up_one()

        with alembic_engine.connect() as connection:
            items = connection.execute(
                sqlalchemy.text("SELECT item_id FROM enrichment_links")
            ).scalars()
            types = connection.execute(
                sqlalchemy.text("SELECT type_id FROM enrichment_type_sources")
            ).scalars()
            assert list(items) == [item]
            assert list(types) == [node_type]
    finally:
        with alembic_engine.begin() as connection:
            for statement, ids in (
                (
                    "DELETE FROM enrichment_links WHERE item_id = ANY(:ids)",
                    [item, gone_item],
                ),
                (
                    "DELETE FROM enrichment_type_sources WHERE type_id = ANY(:ids)",
                    [node_type, gone_type],
                ),
                ("DELETE FROM nodes WHERE id = ANY(:ids)", [item]),
                ("DELETE FROM node_types WHERE id = ANY(:ids)", [node_type]),
            ):
                connection.execute(sqlalchemy.text(statement), {"ids": ids})
        alembic_runner.migrate_up_to("heads")


_BEFORE_SOURCE_ORDER = "b9f4e6a2c8d1"


def test_type_sources_keep_the_order_they_were_shown_in(
    alembic_runner: MigrationContext, alembic_engine: sqlalchemy.Engine
) -> None:
    """Each type's sources are numbered by provider, from 0, a type at a time."""
    first, second = uuid.uuid4(), uuid.uuid4()
    source = sqlalchemy.text(
        """
        INSERT INTO enrichment_type_sources (id, owner_id, type_id, provider,
                                             kind, mapping, created_at, updated_at)
        VALUES (:id, :owner, :type, :provider, 'x', '{}', now(), now())
        """
    )
    alembic_runner.migrate_down_to(_BEFORE_SOURCE_ORDER)
    try:
        with alembic_engine.begin() as connection:
            for type_id, provider in (
                (first, "tmdb"),
                (first, "open_library"),
                (second, "tmdb"),
            ):
                connection.execute(
                    source,
                    {
                        "id": uuid.uuid4(),
                        "owner": _ALICE,
                        "type": type_id,
                        "provider": provider,
                    },
                )

        alembic_runner.migrate_up_one()

        with alembic_engine.connect() as connection:
            placed = connection.execute(
                sqlalchemy.text(
                    """
                    SELECT type_id, provider, position FROM enrichment_type_sources
                    WHERE type_id = ANY(:ids) ORDER BY type_id, position
                    """
                ),
                {"ids": [first, second]},
            ).all()
        by_type = {
            type_id: [(p, n) for t, p, n in placed if t == type_id]
            for type_id in (first, second)
        }
        assert by_type[first] == [("open_library", 0), ("tmdb", 1)]
        assert by_type[second] == [("tmdb", 0)]
    finally:
        with alembic_engine.begin() as connection:
            connection.execute(
                sqlalchemy.text(
                    "DELETE FROM enrichment_type_sources WHERE type_id = ANY(:ids)"
                ),
                {"ids": [first, second]},
            )
        alembic_runner.migrate_up_to("heads")


_BEFORE_POLYGONS = "b9d5f1a3c7e2"


def _square(low: int, high: int) -> list[list[int]]:
    return [[low, low], [high, low], [high, high], [low, high], [low, low]]


def test_an_areas_rings_are_sorted_into_polygons_and_back(
    alembic_runner: MigrationContext, alembic_engine: sqlalchemy.Engine
) -> None:
    """A hole goes with its edge; what only overlaps or is apart stands alone."""
    edge, hole, island = _square(0, 20), _square(2, 18), _square(4, 16)
    overlapping, apart = _square(10, 30), _square(40, 50)
    touching = [[0, 0], [8, 1], [1, 8], [0, 0]]
    outlines = {
        uuid.uuid4(): ([hole, edge, island], [[edge, hole], [island]]),
        uuid.uuid4(): ([edge, overlapping, apart], [[edge], [overlapping], [apart]]),
        uuid.uuid4(): ([edge, touching], [[edge, touching]]),
    }
    insert = sqlalchemy.text(
        """
        INSERT INTO areas (id, name, outline, created_at, updated_at)
        VALUES (:id, 'a', CAST(:outline AS jsonb), now(), now())
        """
    )
    read = sqlalchemy.text("SELECT id, outline FROM areas")
    alembic_runner.migrate_down_to(_BEFORE_POLYGONS)
    try:
        with alembic_engine.begin() as connection:
            for area_id, (rings, _) in outlines.items():
                connection.execute(
                    insert, {"id": area_id, "outline": json.dumps(rings)}
                )

        alembic_runner.migrate_up_one()

        with alembic_engine.connect() as connection:
            upgraded = {row.id: row.outline for row in connection.execute(read)}
        for area_id, (_, polygons) in outlines.items():
            assert sorted(upgraded[area_id]) == sorted(polygons)

        alembic_runner.migrate_down_one()

        with alembic_engine.connect() as connection:
            downgraded = {row.id: row.outline for row in connection.execute(read)}
        for area_id, (rings, _) in outlines.items():
            assert sorted(downgraded[area_id]) == sorted(rings)
    finally:
        with alembic_engine.begin() as connection:
            connection.execute(sqlalchemy.text("DELETE FROM areas"))
        alembic_runner.migrate_up_to("head")


_BEFORE_DURATIONS = "d3b6c9e2f5a8"


def test_time_settings_become_text_with_a_unit_and_back(
    alembic_runner: MigrationContext, alembic_engine: sqlalchemy.Engine
) -> None:
    """A stored number of hours becomes `<n> h` under the new key, and back."""
    rows = {
        "backup.user_export_ttl_hours": 48,
        "enrichment_tmdb.cache_hours": 6,
        "backup.keep_last": 3,
    }
    odd = "enrichment_igdb.cache_hours"
    alembic_runner.migrate_down_to(_BEFORE_DURATIONS)
    try:
        with alembic_engine.begin() as connection:
            for key, value in (rows | {odd: "six"}).items():
                connection.execute(
                    sqlalchemy.text(
                        """
                        INSERT INTO setting_values (id, scope, key, value, updated_at)
                        VALUES (:id, 'instance', :key, CAST(:value AS jsonb), now())
                        """
                    ),
                    {"id": uuid.uuid4(), "key": key, "value": json.dumps(value)},
                )

        alembic_runner.migrate_up_one()

        def stored() -> dict[str, object]:
            with alembic_engine.connect() as connection:
                return {
                    row.key: row.value
                    for row in connection.execute(
                        sqlalchemy.text("SELECT key, value FROM setting_values")
                    )
                }

        assert stored() == {
            "backup.user_export_ttl": "48 h",
            "enrichment_tmdb.cache_ttl": "6 h",
            "backup.keep_last": 3,
        }

        with alembic_engine.begin() as connection:
            connection.execute(
                sqlalchemy.text(
                    """
                    UPDATE setting_values SET value = '"2 days"'
                    WHERE key = 'backup.user_export_ttl'
                    """
                )
            )
        alembic_runner.migrate_down_one()
        assert stored() == rows
    finally:
        alembic_runner.migrate_down_to(_BEFORE_DURATIONS)
        with alembic_engine.begin() as connection:
            connection.execute(sqlalchemy.text("DELETE FROM setting_values"))
        alembic_runner.migrate_up_to("heads")
