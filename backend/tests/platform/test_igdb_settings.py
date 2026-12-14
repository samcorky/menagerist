"""IGDB's settings: off until turned on, a secret, and its published rate."""

from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from app.platform.config import IgdbSettings, get_igdb_settings
from app.platform.config._discovery import discover

if TYPE_CHECKING:
    from collections.abc import Iterator

SECRET = "not-a-real-twitch-secret"
ID_VARIABLE = "MENAGERIST_ENRICHMENT_IGDB_CLIENT_ID"
SECRET_VARIABLE = "MENAGERIST_ENRICHMENT_IGDB_CLIENT_SECRET"


@pytest.fixture(autouse=True)
def _no_application(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A developer's own application is not read."""
    monkeypatch.delenv(ID_VARIABLE, raising=False)
    monkeypatch.delenv(SECRET_VARIABLE, raising=False)
    get_igdb_settings.cache_clear()
    yield
    get_igdb_settings.cache_clear()


def test_igdb_is_off_and_asked_no_faster_than_it_allows() -> None:
    """A fresh install contacts nothing, and IGDB allows four a second."""
    settings = IgdbSettings(_env_file=None)

    assert settings.enabled is False
    assert (settings.client_id, settings.client_secret) == (None, None)
    assert settings.lookups_per_second == 4
    with pytest.raises(ValidationError):
        IgdbSettings(_env_file=None, lookups_per_second=5)


def test_the_application_is_read_from_its_variables_and_the_secret_never_shown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The secret is deployment-only and no repr or dump gives it away."""
    monkeypatch.setenv(ID_VARIABLE, "an-id")
    monkeypatch.setenv(SECRET_VARIABLE, SECRET)
    settings = get_igdb_settings()

    assert settings.client_id is not None
    assert settings.client_id.get_secret_value() == "an-id"
    assert settings.client_secret is not None
    assert settings.client_secret.get_secret_value() == SECRET
    assert "an-id" not in repr(settings)
    assert SECRET not in repr(settings)
    assert SECRET not in settings.model_dump_json()


def test_neither_credential_is_an_app_setting() -> None:
    """Only the switch, cache and rate can be changed in the app."""
    keys = {spec.key for spec in discover([IgdbSettings]) if spec.tunable}

    assert keys == {
        "enrichment_igdb.enabled",
        "enrichment_igdb.cache_hours",
        "enrichment_igdb.forget_on_upgrade",
        "enrichment_igdb.lookups_per_second",
    }
