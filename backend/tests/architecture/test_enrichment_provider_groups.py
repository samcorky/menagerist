"""Each enrichment provider has its own settings group, named for its key."""

import re
from typing import TYPE_CHECKING

from app.modules.enrichment.adapters.api.dependencies import get_provider_registry
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application import setting_keys
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.platform.config import ALL_SETTINGS
from app.platform.config.enrichment import (
    PROVIDER_GROUP_PREFIX,
    EnrichmentProviderSettings,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider


def _provider_groups() -> dict[str, type[EnrichmentProviderSettings]]:
    return {
        cls.group: cls
        for cls in ALL_SETTINGS
        if issubclass(cls, EnrichmentProviderSettings) and cls.group is not None
    }


def _problems(providers: Iterable[EnrichmentProvider]) -> list[str]:
    """What is wrong with the providers' settings groups, one line each."""
    groups = _provider_groups()
    found: list[str] = []
    for provider in providers:
        key = provider.info.key
        group = groups.get(f"{PROVIDER_GROUP_PREFIX}{key}")
        if group is None:
            found.append(f"{key}: no settings group {PROVIDER_GROUP_PREFIX}{key}")
        elif group().enabled is not False:
            found.append(f"{key}: must be off by default")
    return found


def test_every_provider_has_a_settings_group_that_is_off_by_default() -> None:
    """A provider cannot be added without the group that holds its switch."""
    assert _problems(get_provider_registry().all()) == []


def test_the_check_finds_a_provider_with_no_settings_group() -> None:
    """The check above is not vacuous: a provider with no group is reported."""
    ghost = InMemoryEnrichmentProvider(
        ProviderInfo(
            key="ghost", label="Ghost", kinds=(RecordKind(key="x", label="X"),)
        ),
        {},
    )

    assert _problems([ghost]) == ["ghost: no settings group enrichment_ghost"]


def test_the_module_and_the_settings_agree_on_the_group_prefix() -> None:
    """The application reads `enrichment_<key>.enabled`; the settings declare it."""
    assert setting_keys.PROVIDER_GROUP_PREFIX == PROVIDER_GROUP_PREFIX


def test_every_provider_settings_group_is_named_for_a_provider_key() -> None:
    """A group that is a provider's is `enrichment_<key>` with a key that is a name."""
    for group in _provider_groups():
        assert re.fullmatch(rf"{PROVIDER_GROUP_PREFIX}[a-z][a-z0-9_]{{0,63}}", group), (
            group
        )
