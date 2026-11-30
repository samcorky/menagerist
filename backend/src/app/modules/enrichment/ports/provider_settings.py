from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from app.modules.enrichment.domain.provider import ProviderPolicy


class ProviderSettings(Protocol):
    """Which providers an administrator has turned on.

    Every provider is off by default: nothing contacts an outside service until its
    own switch is on.
    """

    async def is_enabled(self, provider_key: str) -> bool:
        """Return whether the provider with `provider_key` is turned on."""
        ...

    async def policy(self, provider_key: str) -> ProviderPolicy:
        """Return how long its lookups are kept and how fast it may be asked."""
        ...
