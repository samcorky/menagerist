from datetime import timedelta
from typing import TYPE_CHECKING

from app.modules.enrichment.domain.provider import ProviderPolicy

if TYPE_CHECKING:
    from collections.abc import Iterable


class InMemoryProviderSettings:
    """`ProviderSettings` held in memory, for tests; nothing is on until it is named."""

    def __init__(self, enabled: Iterable[str] = ()) -> None:
        """Initialise with the keys that are turned on."""
        self._enabled = set(enabled)
        self.default_policy = ProviderPolicy(
            cache_ttl=timedelta(hours=24), lookups_per_second=1
        )

    async def is_enabled(self, provider_key: str) -> bool:
        """Return whether the provider is turned on."""
        return provider_key in self._enabled

    async def policy(self, provider_key: str) -> ProviderPolicy:
        """Return the policy a test set, a day's cache and one lookup a second."""
        return self.default_policy

    def turn_on(self, provider_key: str) -> None:
        """Turn a provider on."""
        self._enabled.add(provider_key)
