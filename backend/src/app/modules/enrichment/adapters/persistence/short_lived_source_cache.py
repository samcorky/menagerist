"""A source's cached lookups, kept in the shared short-lived store."""

from typing import TYPE_CHECKING

from app.modules.enrichment.adapters.providers.cached_provider import cache_namespace

if TYPE_CHECKING:
    from app.shared_kernel.short_lived_store import ShortLivedStore


class ShortLivedSourceCache:
    """`SourceCache` over a `ShortLivedStore`.

    Only the source's cache namespace is cleared, never the throttle, the pause or the
    health rows, so clearing cannot let a source be asked faster than its setting.
    """

    def __init__(self, store: ShortLivedStore) -> None:
        """Clear cached lookups in `store`."""
        self._store = store

    async def clear(self, provider_key: str) -> int:
        """Forget every cached lookup of the source and say how many there were."""
        return await self._store.clear(cache_namespace(provider_key))
