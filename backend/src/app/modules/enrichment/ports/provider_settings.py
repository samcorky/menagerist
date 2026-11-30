from typing import Protocol


class ProviderSettings(Protocol):
    """Which providers an administrator has turned on.

    Every provider is off by default: nothing contacts an outside service until its
    own switch is on.
    """

    async def is_enabled(self, provider_key: str) -> bool:
        """Return whether the provider with `provider_key` is turned on."""
        ...
