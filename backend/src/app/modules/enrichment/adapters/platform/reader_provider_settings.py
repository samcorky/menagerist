from datetime import timedelta
from typing import TYPE_CHECKING

from app.modules.enrichment.application.setting_keys import (
    provider_cache_hours_key,
    provider_enabled_key,
    provider_rate_key,
)
from app.modules.enrichment.domain.provider import ProviderPolicy

if TYPE_CHECKING:
    from app.shared_kernel.settings import SettingsReader


class ReaderProviderSettings:
    """`ProviderSettings` read from each provider's own settings group."""

    def __init__(self, reader: SettingsReader) -> None:
        """Initialise with the settings reader."""
        self._reader = reader

    async def is_enabled(self, provider_key: str) -> bool:
        """Return the provider's `enrichment_<key>.enabled` setting."""
        return await self._reader.get(provider_enabled_key(provider_key))

    async def policy(self, provider_key: str) -> ProviderPolicy:
        """Return the provider's cache lifetime and rate settings."""
        hours = await self._reader.get(provider_cache_hours_key(provider_key))
        rate = await self._reader.get(provider_rate_key(provider_key))
        return ProviderPolicy(cache_ttl=timedelta(hours=hours), lookups_per_second=rate)
