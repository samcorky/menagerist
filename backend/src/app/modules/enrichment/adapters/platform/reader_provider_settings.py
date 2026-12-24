from typing import TYPE_CHECKING

from app.modules.enrichment.application.setting_keys import (
    provider_cache_ttl_key,
    provider_enabled_key,
    provider_forget_key,
    provider_rate_key,
)
from app.modules.enrichment.domain.provider import ProviderPolicy
from app.platform.units import duration_of

if TYPE_CHECKING:
    from collections.abc import Callable

    from app.shared_kernel.settings import SettingsReader


class ReaderProviderSettings:
    """`ProviderSettings` read from each provider's own settings group.

    It is kept for the life of the process (the providers hold it), so it makes a
    reader for each question and never holds an answer: a source turned on or a rate
    changed through any process is seen at once.
    """

    def __init__(self, reader: Callable[[], SettingsReader]) -> None:
        """Initialise with what makes a settings reader."""
        self._reader = reader

    async def is_enabled(self, provider_key: str) -> bool:
        """Return the provider's `enrichment_<key>.enabled` setting."""
        return await self._reader().get(provider_enabled_key(provider_key))

    async def policy(self, provider_key: str) -> ProviderPolicy:
        """Return the provider's cache and rate settings."""
        reader = self._reader()
        cache_ttl = await reader.get(provider_cache_ttl_key(provider_key))
        rate = await reader.get(provider_rate_key(provider_key))
        return ProviderPolicy(
            cache_ttl=duration_of(cache_ttl),
            lookups_per_second=rate,
            forget_on_upgrade=await reader.get(provider_forget_key(provider_key)),
        )
