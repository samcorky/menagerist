"""TMDB's settings: off until turned on, a token that stays secret, and its terms."""

from typing import TYPE_CHECKING

from structlog.testing import capture_logs

import app.platform.config as config
from app.entrypoints.api import startup
from app.modules.settings.adapters.platform.deployment_catalogue import build_catalogue
from app.modules.settings.domain.setting import SettingScope
from app.platform.config import TmdbSettings
from app.platform.config._discovery import discover

if TYPE_CHECKING:
    import pytest

TOKEN = "eyJ-not-a-real-tmdb-token"


def test_tmdb_is_off_and_has_no_token_until_they_are_set() -> None:
    """A fresh install contacts nothing: the switch is off and there is no token."""
    settings = TmdbSettings()

    assert settings.enabled is False
    assert settings.read_token is None


def test_the_token_is_read_from_its_own_variable_and_never_shown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The token is a deployment-only secret that no repr or dump gives away."""
    monkeypatch.setenv("MENAGERIST_ENRICHMENT_TMDB_READ_TOKEN", TOKEN)
    settings = TmdbSettings()

    assert settings.read_token is not None
    assert settings.read_token.get_secret_value() == TOKEN
    assert TOKEN not in repr(settings)
    assert TOKEN not in str(settings.model_dump())
    assert TOKEN not in settings.model_dump_json()


def test_the_token_is_not_an_app_setting() -> None:
    """Only the switch, cache and rate can be changed in the app, never the token."""
    keys = {spec.key for spec in discover([TmdbSettings]) if spec.tunable}

    assert keys == {
        "enrichment_tmdb.enabled",
        "enrichment_tmdb.cache_hours",
        "enrichment_tmdb.forget_on_upgrade",
        "enrichment_tmdb.lookups_per_second",
    }


def test_the_switch_says_tmdb_is_for_non_commercial_use() -> None:
    """TMDB's terms allow personal use only, so the setting says so where it is set."""
    catalogue = build_catalogue(
        discover([TmdbSettings]), {TmdbSettings: TmdbSettings()}
    )
    descriptor = catalogue.descriptor("enrichment_tmdb.enabled")

    assert descriptor.scope is SettingScope.INSTANCE
    assert "non-commercial" in (descriptor.description or "")


def test_the_startup_log_does_not_contain_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Logging the instance settings at start-up masks the token."""
    monkeypatch.setenv("MENAGERIST_ENRICHMENT_TMDB_READ_TOKEN", TOKEN)
    config.get_tmdb_settings.cache_clear()
    try:
        with capture_logs() as logs:
            startup.log_instance_settings()
    finally:
        config.get_tmdb_settings.cache_clear()

    assert logs
    assert TOKEN not in str(logs)
