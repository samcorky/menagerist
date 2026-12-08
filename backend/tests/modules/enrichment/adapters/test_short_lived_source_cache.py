"""ShortLivedSourceCache: forget one source's cached lookups and nothing else."""

from datetime import timedelta

from app.modules.enrichment.adapters.persistence.short_lived_source_cache import (
    ShortLivedSourceCache,
)
from app.modules.enrichment.adapters.providers.cached_provider import cache_namespace
from app.shared_kernel.short_lived_store import InMemoryShortLivedStore

TTL = timedelta(hours=1)


async def test_it_removes_only_the_named_sources_cached_answers_and_counts_them() -> (
    None
):
    """Another source's cache, and the throttle and health rows, are left alone."""
    store = InMemoryShortLivedStore()
    for key in ("a", "b"):
        await store.put(cache_namespace("films"), key, 1, ttl=TTL)
    await store.put(cache_namespace("books"), "x", 1, ttl=TTL)
    await store.put("enrichment_health", "films", 1, ttl=TTL)
    cache = ShortLivedSourceCache(store)

    removed = await cache.clear("films")

    assert removed == 2
    assert await store.get(cache_namespace("films"), "a") is None
    assert await store.get(cache_namespace("books"), "x") == 1
    assert await store.get("enrichment_health", "films") == 1


async def test_a_source_with_nothing_cached_clears_nothing() -> None:
    """Not an error."""
    assert await ShortLivedSourceCache(InMemoryShortLivedStore()).clear("films") == 0
