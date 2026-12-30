"""`settings set`, `get` and `reset` on real Postgres, history included."""

from typing import TYPE_CHECKING, Any

import pytest
import sqlalchemy

from app.entrypoints.api.shared import settings_reader
from app.entrypoints.cli import settings as settings_cli
from app.platform.database import get_engine, get_session_factory

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = pytest.mark.integration


def _fresh_engine() -> None:
    """Each command runs its own event loop, so drop the pooled connections."""
    get_session_factory.cache_clear()
    get_engine.cache_clear()


@pytest.fixture
def database(postgres_url: str, postgres_sync_url: str) -> Iterator[str]:
    """No saved settings; cleaned afterwards. `postgres_url` migrates the database."""
    del postgres_url

    def wipe() -> None:
        engine = sqlalchemy.create_engine(postgres_sync_url)
        with engine.begin() as connection:
            connection.execute(sqlalchemy.text("DELETE FROM setting_values"))
        engine.dispose()

    _fresh_engine()
    settings_reader.get_settings_catalogue.cache_clear()
    wipe()
    try:
        yield postgres_sync_url
    finally:
        _fresh_engine()
        wipe()


def _value(report: Any) -> object:  # noqa: ANN401
    return report.value["value"]


def test_set_get_and_reset_a_setting(database: str) -> None:
    """The value is saved and read back, then forgotten."""
    default = _value(settings_cli.get_setting("backup.keep_last"))
    _fresh_engine()
    settings_cli.set_setting("backup.keep_last", "21")
    _fresh_engine()
    assert _value(settings_cli.get_setting("backup.keep_last")) == 21
    engine = sqlalchemy.create_engine(database)
    with engine.connect() as connection:
        saved = connection.execute(
            sqlalchemy.text(
                "SELECT value FROM setting_values WHERE key = 'backup.keep_last'"
            )
        ).scalar_one()
    engine.dispose()
    assert saved == 21
    _fresh_engine()
    settings_cli.reset_setting("backup.keep_last")
    _fresh_engine()
    assert _value(settings_cli.get_setting("backup.keep_last")) == default
