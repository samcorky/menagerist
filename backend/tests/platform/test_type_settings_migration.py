import json
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.platform import alembic_runner
from app.platform.config import get_database_settings

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy import Connection
    from testcontainers.postgres import PostgresContainer

pytestmark = pytest.mark.integration

BEFORE = "d1f7b3a9c5e2"
AFTER = "a3d9f1c7e5b2"
NOW = datetime(2026, 12, 8, tzinfo=UTC)


@pytest.fixture
def old_schema(
    postgres_container: PostgresContainer, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Connection]:
    """A scratch database upgraded to the revision before type settings."""
    sync_url = make_url(postgres_container.get_connection_url(driver="psycopg"))
    name = f"type_settings_{uuid.uuid4().hex[:8]}"
    admin_engine = create_engine(sync_url, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    async_url = make_url(postgres_container.get_connection_url(driver="asyncpg")).set(
        database=name
    )
    monkeypatch.setenv("MENAGERIST_DATABASE_URL", async_url.render_as_string(False))
    get_database_settings.cache_clear()
    alembic_runner.upgrade(BEFORE)
    engine = create_engine(sync_url.set(database=name))
    with engine.connect() as conn:
        yield conn
    engine.dispose()
    get_database_settings.cache_clear()
    with admin_engine.connect() as conn:
        conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    admin_engine.dispose()


def _type(conn: Connection, slug: str, schema: dict[str, Any] | None) -> None:
    conn.execute(
        text(
            """INSERT INTO node_types (id, owner_id, slug, label, attributes_schema,
            created_at, updated_at) VALUES (:id, NULL, :slug, :slug,
            CAST(:s AS jsonb), :now, :now)"""
        ),
        {
            "id": uuid.uuid7(),
            "slug": slug,
            "s": None if schema is None else json.dumps(schema),
            "now": NOW,
        },
    )


def _read(conn: Connection, slug: str, column: str) -> dict[str, Any] | None:
    row = conn.execute(
        text(f"SELECT {column} FROM node_types WHERE slug = :slug"), {"slug": slug}
    ).scalar_one()
    return cast("dict[str, Any] | None", row)


def test_the_choices_move_out_of_the_schema_and_everything_else_stays(
    old_schema: Connection,
) -> None:
    """The choices move out of the schema and everything else stays."""
    fields = {"year": {"type": "number", "x-menagerist": {"kind": "number"}}}
    _type(
        old_schema,
        "poster",
        {
            "type": "object",
            "properties": fields,
            "x-menagerist": {
                "version": 1,
                "layout": [{"key": "year"}],
                "source_picture": False,
                "connections_first": True,
                "card_fit": "fit",
                "card_style": "picture",
            },
        },
    )
    _type(old_schema, "plain", {"type": "object", "properties": fields})
    _type(old_schema, "fieldless", {"x-menagerist": {"version": 1, "card_fit": "fit"}})
    _type(old_schema, "empty", None)
    old_schema.commit()

    alembic_runner.upgrade(AFTER)

    assert _read(old_schema, "poster", "settings") == {
        "source_picture": False,
        "connections_first": True,
        "card_fit": "fit",
        "card_style": "picture",
    }
    assert _read(old_schema, "poster", "attributes_schema") == {
        "type": "object",
        "properties": fields,
        "x-menagerist": {"version": 1, "layout": [{"key": "year"}]},
    }
    assert _read(old_schema, "fieldless", "settings") == {"card_fit": "fit"}
    assert _read(old_schema, "fieldless", "attributes_schema") == {
        "x-menagerist": {"version": 1}
    }
    for slug in ("plain", "empty"):
        assert _read(old_schema, slug, "settings") == {}
    plain = _read(old_schema, "plain", "attributes_schema")
    assert plain is not None
    assert plain["properties"] == fields
    assert _read(old_schema, "empty", "attributes_schema") is None


def test_downgrading_puts_the_choices_back_in_the_schema(
    old_schema: Connection,
) -> None:
    """Downgrading puts the choices back in the schema."""
    _type(
        old_schema,
        "poster",
        {"type": "object", "x-menagerist": {"version": 1, "card_style": "picture"}},
    )
    old_schema.commit()
    alembic_runner.upgrade(AFTER)
    old_schema.commit()

    alembic_runner.downgrade(BEFORE)
    old_schema.commit()

    assert _read(old_schema, "poster", "attributes_schema") == {
        "type": "object",
        "x-menagerist": {"version": 1, "card_style": "picture"},
    }
