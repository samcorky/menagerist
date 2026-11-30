from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable


class InMemoryProviderSettings:
    """`ProviderSettings` held in memory, for tests; nothing is on until it is named."""

    def __init__(self, enabled: Iterable[str] = ()) -> None:
        """Initialise with the keys that are turned on."""
        self._enabled = set(enabled)

    async def is_enabled(self, provider_key: str) -> bool:
        """Return whether the provider is turned on."""
        return provider_key in self._enabled

    def turn_on(self, provider_key: str) -> None:
        """Turn a provider on."""
        self._enabled.add(provider_key)
