"""`content export`, `import` and `imports` on real Postgres, with the real wiring."""

from typing import TYPE_CHECKING

import pytest
import sqlalchemy

import app.entrypoints.cli  # noqa: F401  (wires the real first-run claim into the CLI)
from app.entrypoints.cli import content
from app.modules.identity.adapters.cli.identity_app import create_account
from app.platform.config.media import get_media_settings
from app.platform.database import get_engine, get_session_factory

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = pytest.mark.integration

_TABLES = ("item_imports", "api_tokens", "sessions", "users", "edges", "nodes")


def _fresh_engine() -> None:
    """Each command runs its own event loop, so drop the pooled connections."""
    get_session_factory.cache_clear()
    get_engine.cache_clear()


@pytest.fixture
def database(
    postgres_url: str,
    postgres_sync_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[str]:
    """One account and nothing else; uploads kept under `tmp_path`; cleaned after."""
    del postgres_url  # migrates the database

    def wipe() -> None:
        engine = sqlalchemy.create_engine(postgres_sync_url)
        with engine.begin() as connection:
            for table in _TABLES:
                connection.execute(sqlalchemy.text(f"DELETE FROM {table}"))
        engine.dispose()

    monkeypatch.setenv("MENAGERIST_MEDIA_STORAGE_PATH", str(tmp_path / "media"))
    monkeypatch.setenv(
        "MENAGERIST_IDENTITY_INITIAL_PASSWORD", "a very secret passphrase"
    )
    get_media_settings.cache_clear()
    _fresh_engine()
    wipe()
    create_account(username="alice", role="admin")
    _fresh_engine()
    try:
        yield postgres_sync_url
    finally:
        _fresh_engine()
        get_media_settings.cache_clear()
        wipe()


def test_export_then_import_it_again(database: str, tmp_path: Path) -> None:
    """The zip written is one the import takes, and the import is queued."""
    output = tmp_path / "alice.zip"
    exported = content.export(output, username="alice")
    assert output.stat().st_size == exported.value["size"]  # type: ignore[index]
    _fresh_engine()
    queued = content.import_file(output, username="alice", yes=True)
    assert queued.value["kind"] == "bundle"  # type: ignore[index]
    assert queued.value["status"] == "queued"  # type: ignore[index]
    _fresh_engine()
    listed = content.imports(username="alice").value
    assert isinstance(listed, list)
    assert [row["id"] for row in listed] == [queued.value["id"]]  # type: ignore[index]
    engine = sqlalchemy.create_engine(database)
    with engine.connect() as connection:
        status = connection.execute(
            sqlalchemy.text("SELECT status FROM item_imports")
        ).scalar_one()
    engine.dispose()
    assert status == "queued"
