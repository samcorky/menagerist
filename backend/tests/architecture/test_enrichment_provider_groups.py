"""Each enrichment provider has its own settings group, named for its key."""

import re

from app.modules.enrichment.adapters.api.dependencies import get_provider_registry
from app.modules.enrichment.application import setting_keys
from app.platform.config import ALL_SETTINGS
from app.platform.config.enrichment import (
    PROVIDER_GROUP_PREFIX,
    EnrichmentProviderSettings,
)


def _provider_groups() -> dict[str, type[EnrichmentProviderSettings]]:
    return {
        cls.group: cls
        for cls in ALL_SETTINGS
        if issubclass(cls, EnrichmentProviderSettings) and cls.group is not None
    }


def test_every_provider_has_a_settings_group_that_is_off_by_default() -> None:
    """A provider cannot be added without the group that holds its switch."""
    groups = _provider_groups()

    for provider in get_provider_registry().all():
        key = provider.info.key
        group = groups.get(f"{PROVIDER_GROUP_PREFIX}{key}")
        assert group is not None, (
            f"{key}: no settings group {PROVIDER_GROUP_PREFIX}{key}"
        )
        assert group().enabled is False, f"{key}: must be off by default"

    """The application reads `enrichment_<key>.enabled`; the settings declare it."""
    """The application reads `enrichment_<key>.enabled`; the settings declare it."""
    assert setting_keys.PROVIDER_GROUP_PREFIX == PROVIDER_GROUP_PREFIX


def test_every_provider_settings_group_is_named_for_a_provider_key() -> None:
    """A group that is a provider's is `enrichment_<key>` with a key that is a name."""
    for group in _provider_groups():
        assert re.fullmatch(rf"{PROVIDER_GROUP_PREFIX}[a-z][a-z0-9_]{{0,63}}", group), (
            group
        )
