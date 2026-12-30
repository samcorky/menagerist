"""The `identity` CLI on real Postgres, including the existing-data claim."""

import asyncio
import getpass
import uuid
from typing import TYPE_CHECKING, cast

import pytest
import sqlalchemy
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.entrypoints.cli  # noqa: F401  (wires the real claim into the CLI)
from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos
from app.modules.graph.domain.node import Node
from app.modules.identity.adapters.cli.identity_app import (
    create_account,
    list_accounts,
    reset_password,
)
from app.modules.identity.adapters.cli.token_app import (
    create as token_create,
    list_tokens as token_list,
    revoke as token_revoke,
)
from app.platform.database import get_engine, get_session_factory

if TYPE_CHECKING:
    from collections.abc import Iterator

    from app.platform.cli_output import Report

pytestmark = pytest.mark.integration

PASSWORD_ENV_VAR = "MENAGERIST_IDENTITY_INITIAL_PASSWORD"

PASSWORD = "a very secret passphrase"


@pytest.fixture
def database(
    postgres_url: str, postgres_sync_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[str]:
    """An empty users table and one ownerless item; cleaned afterwards."""

    def wipe() -> None:
        engine = sqlalchemy.create_engine(postgres_sync_url)
        with engine.begin() as connection:
            for table in ("api_tokens", "sessions", "users", "edges", "nodes"):
                connection.execute(sqlalchemy.text(f"DELETE FROM {table}"))
        engine.dispose()

    async def seed() -> None:
        engine = create_async_engine(postgres_url)
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            node = Node.create(owner_id=uuid.UUID(int=0), name="legacy")
            node.owner_id = None
            await build_graph_repos(session).nodes.add(node)
            await session.commit()
        await engine.dispose()

    # An earlier test in this worker may have left connections pooled on an event
    # loop that has since ended; the commands below each run their own loop.
    get_session_factory.cache_clear()
    get_engine.cache_clear()
    wipe()
    asyncio.run(seed())
    monkeypatch.setenv(PASSWORD_ENV_VAR, PASSWORD)
    try:
        yield postgres_sync_url
    finally:
        get_session_factory.cache_clear()
        get_engine.cache_clear()
        wipe()


def _fresh_engine() -> None:
    """Each command runs its own event loop, so drop the pooled connections."""
    get_session_factory.cache_clear()
    get_engine.cache_clear()


def _rows(sync_url: str, sql: str) -> list[tuple[object, ...]]:
    engine = sqlalchemy.create_engine(sync_url)
    with engine.connect() as connection:
        rows = [tuple(row) for row in connection.execute(sqlalchemy.text(sql))]
    engine.dispose()
    return rows


def test_create_account_reset_password_and_list(database: str) -> None:
    """First admin claims existing data; a second does not; reset forces a change."""
    created = create_account(username="sam", role="admin")
    first = _rows(database, "SELECT id, role, password_expired FROM users")
    assert [(row[1], row[2]) for row in first] == [("admin", False)]
    assert _rows(database, "SELECT owner_id FROM nodes") == [(first[0][0],)]
    assert "1 items" in str(created["message"])

    _fresh_engine()
    create_account(username="bob", role="admin")
    _fresh_engine()
    reset_password(username="bob", from_settings=True)
    _fresh_engine()
    listing = list_accounts()

    bob = _rows(
        database,
        "SELECT role, password_expired FROM users WHERE username = 'bob'",
    )
    assert bob == [("admin", True)]
    assert _rows(database, "SELECT owner_id FROM nodes") == [(first[0][0],)]
    rows = {row["username"]: row for row in listing.value}  # type: ignore[attr-defined]
    for name in ("sam", "bob"):
        assert (rows[name]["role"], rows[name]["status"]) == ("admin", "active")
    assert "scrypt$" not in str(listing.value)


def _value(report: Report) -> dict[str, object]:
    return cast("dict[str, object]", report.value)


def _token_rows(report: Report) -> list[dict[str, object]]:
    return cast("list[dict[str, object]]", report.value)


def test_token_create_list_and_revoke(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A token made from the shell is stored hashed, listed, then revoked."""
    create_account(username="sam", role="admin")
    _fresh_engine()
    monkeypatch.setattr(getpass, "getpass", lambda _prompt="": PASSWORD)

    created = _value(
        token_create(username="sam", name="prometheus", grant=["system:metrics:read"])
    )
    _fresh_engine()
    (row,) = _token_rows(token_list(username="sam"))

    stored = _rows(database, "SELECT id, name, secret_hash FROM api_tokens")
    assert [(r[0], r[1]) for r in stored] == [(created["id"], "prometheus")]
    assert str(created["token"]) not in str(stored[0][2])
    assert (row["name"], row["grants"]) == ("prometheus", "system:metrics:read")

    _fresh_engine()
    token_revoke(username="sam", id=uuid.UUID(str(row["id"])))
    assert _rows(database, "SELECT id FROM api_tokens") == []
