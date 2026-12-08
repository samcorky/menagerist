from typing import Protocol


class SourceCache(Protocol):
    """The lookups kept for each outside source, so they can be forgotten."""

    async def clear(self, provider_key: str) -> int:
        """Forget every cached lookup of one source and return how many there were."""
        ...
