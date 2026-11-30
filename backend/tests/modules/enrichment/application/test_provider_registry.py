from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.errors import (
    ProviderDisabledError,
    UnknownProviderError,
)

if TYPE_CHECKING:
    from app.modules.enrichment.adapters.providers.in_memory_provider import (
        InMemoryEnrichmentProvider,
    )


async def test_every_provider_is_off_until_an_administrator_names_it(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Nothing is enabled by default, and none is called while it is off."""
    registry = ProviderRegistry([films, books])
    settings = InMemoryProviderSettings()

    assert await registry.enabled(settings) == []
    with pytest.raises(ProviderDisabledError, match="not turned on"):
        await registry.require_enabled(settings, "films")


async def test_only_the_providers_named_are_enabled_in_key_order(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Enabled providers are ordered by key, and keys that match none are ignored."""
    registry = ProviderRegistry([films, books])
    settings = InMemoryProviderSettings(["films", "books", "not-a-source"])

    enabled = await registry.enabled(settings)

    assert [p.info.key for p in enabled] == ["books", "films"]
    assert (await registry.require_enabled(settings, "films")).info.key == "films"


async def test_a_provider_turned_on_later_is_found(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Turning one on takes effect on the next look."""
    registry = ProviderRegistry([films])
    settings = InMemoryProviderSettings()
    settings.turn_on("films")

    assert [p.info.key for p in await registry.enabled(settings)] == ["films"]


async def test_an_unknown_provider_is_not_found_even_if_named_in_settings(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A key with no provider behind it is not found, enabled or not."""
    registry = ProviderRegistry([films])

    with pytest.raises(UnknownProviderError, match="no enrichment source"):
        await registry.require_enabled(InMemoryProviderSettings(["ghost"]), "ghost")
    with pytest.raises(UnknownProviderError):
        registry.get("ghost")


def test_a_key_that_is_not_a_settings_group_name_is_refused(
    films: InMemoryEnrichmentProvider,
) -> None:
    """The key names `enrichment_<key>`, so it is lower snake case."""
    films._info = replace(films.info, key="Film-DB")

    with pytest.raises(ValueError, match="lower snake case"):
        ProviderRegistry([films])


def test_two_providers_with_one_key_is_a_wiring_mistake(
    films: InMemoryEnrichmentProvider,
) -> None:
    """A repeated key would hide a provider, so it is refused at build time."""
    with pytest.raises(ValueError, match="Two enrichment providers"):
        ProviderRegistry([films, films])
