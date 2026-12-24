"""Discogs' settings: off until turned on, a secret token, and its terms' limits."""

from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from app.platform.config import DiscogsSettings, get_discogs_settings
from app.platform.config._discovery import discover

if TYPE_CHECKING:
    from collections.abc import Iterator

TOKEN = "not-a-real-discogs-token"
VARIABLE = "MENAGERIST_ENRICHMENT_DISCOGS_PERSONAL_ACCESS_TOKEN"


@pytest.fixture(autouse=True)
def _no_token(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A developer's own token is not read."""
    monkeypatch.delenv(VARIABLE, raising=False)
    get_discogs_settings.cache_clear()
    yield
    get_discogs_settings.cache_clear()


def test_discogs_is_off_and_keeps_lookups_for_no_more_than_six_hours() -> None:
    """A fresh install contacts nothing, and its terms allow six hours."""
    settings = DiscogsSettings(_env_file=None)

    assert settings.enabled is False
    assert settings.personal_access_token is None
    assert settings.cache_ttl == "6 h"
    with pytest.raises(ValidationError):
        DiscogsSettings(_env_file=None, cache_ttl="7 h")
    with pytest.raises(ValidationError):
        DiscogsSettings(_env_file=None, lookups_per_second=2)


def test_the_token_is_read_from_its_own_variable_and_never_shown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The token is a deployment-only secret that no repr or dump gives away."""
    monkeypatch.setenv(VARIABLE, TOKEN)
    settings = get_discogs_settings()

    assert settings.personal_access_token is not None
    assert settings.personal_access_token.get_secret_value() == TOKEN
    assert TOKEN not in repr(settings)
    assert TOKEN not in settings.model_dump_json()


def test_the_token_is_not_an_app_setting() -> None:
    """Only the switch, cache and rate can be changed in the app, never the token."""
    keys = {spec.key for spec in discover([DiscogsSettings]) if spec.tunable}

    assert keys == {
        "enrichment_discogs.enabled",
        "enrichment_discogs.cache_ttl",
        "enrichment_discogs.forget_on_upgrade",
        "enrichment_discogs.lookups_per_second",
    }
