"""A provider gets its own settings group with a shared switch, off by default."""

from typing import TYPE_CHECKING

from pydantic import SecretStr  # noqa: TC002 - pydantic resolves this at runtime

from app.modules.settings.adapters.platform.deployment_catalogue import build_catalogue
from app.modules.settings.domain.setting import SettingScope
from app.platform.config._discovery import discover
from app.platform.config.enrichment import EnrichmentProviderSettings

if TYPE_CHECKING:
    import pytest

    from app.modules.settings.adapters.platform.pydantic_settings_catalogue import (
        PydanticSettingsCatalogue,
    )


class DemoSettings(
    EnrichmentProviderSettings, group="enrichment_demo", label="Demo source"
):
    """A provider's own settings: the shared switch plus a secret key."""

    api_key: SecretStr | None = None


def _catalogue() -> PydanticSettingsCatalogue:
    return build_catalogue(discover([DemoSettings]), {DemoSettings: DemoSettings()})


def test_a_provider_is_off_until_an_administrator_turns_it_on() -> None:
    """The shared switch is an instance setting, false by default."""
    descriptor = _catalogue().descriptor("enrichment_demo.enabled")

    assert descriptor.scope is SettingScope.INSTANCE
    assert descriptor.default is False


def test_the_switch_reads_the_providers_own_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The variable is named for the provider, so it is flat and easy to find."""
    monkeypatch.setenv("MENAGERIST_ENRICHMENT_DEMO_ENABLED", "true")

    assert DemoSettings().enabled is True


def test_a_providers_key_is_a_deployment_only_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The key has its own variable, is not an app setting and never shows in a repr."""
    monkeypatch.setenv("MENAGERIST_ENRICHMENT_DEMO_API_KEY", "s3cret")
    settings = DemoSettings()

    assert settings.api_key is not None
    assert settings.api_key.get_secret_value() == "s3cret"
    assert "s3cret" not in repr(settings)
    keys = {spec.key for spec in discover([DemoSettings]) if spec.tunable}
    assert keys == {
        "enrichment_demo.enabled",
        "enrichment_demo.cache_ttl",
        "enrichment_demo.forget_on_upgrade",
        "enrichment_demo.lookups_per_second",
    }


def test_a_provider_keeps_lookups_for_a_day_and_allows_one_a_second() -> None:
    """The defaults are the cautious ones; an administrator can change both."""
    catalogue = _catalogue()

    assert catalogue.descriptor("enrichment_demo.cache_ttl").default == "24 h"
    assert catalogue.descriptor("enrichment_demo.lookups_per_second").default == 1


def test_the_cache_and_the_rate_read_the_providers_own_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both are flat variables named for the provider."""
    monkeypatch.setenv("MENAGERIST_ENRICHMENT_DEMO_CACHE_TTL", "6 h")
    monkeypatch.setenv("MENAGERIST_ENRICHMENT_DEMO_LOOKUPS_PER_SECOND", "3")
    settings = DemoSettings()

    assert (settings.cache_ttl, settings.lookups_per_second) == ("6 h", 3)


def test_open_library_is_off_until_an_administrator_turns_it_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Open Library needs no key, so its group is just the shared switch."""
    from app.platform.config.enrichment_open_library import OpenLibrarySettings

    assert OpenLibrarySettings().enabled is False
    monkeypatch.setenv("MENAGERIST_ENRICHMENT_OPEN_LIBRARY_ENABLED", "true")
    assert OpenLibrarySettings().enabled is True
    descriptor = build_catalogue(
        discover([OpenLibrarySettings]), {OpenLibrarySettings: OpenLibrarySettings()}
    ).descriptor("enrichment_open_library.enabled")
    assert descriptor.scope is SettingScope.INSTANCE
