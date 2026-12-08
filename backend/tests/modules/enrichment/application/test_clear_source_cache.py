"""ClearSourceCache: an administrator forgets what a source's lookups were kept as."""

import uuid

import pytest

from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.clear_source_cache import (
    ClearedSourceCache,
    ClearSourceCache,
    ClearSourceCacheCommand,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.errors import UnknownProviderError
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.shared_kernel.access import Requires
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ForbiddenError

ADMIN = Actor(id=uuid.UUID(int=1), roles=frozenset({"admin"}))


class _Cache:
    """Remembers what it was asked to clear and answers with a count per source."""

    def __init__(self) -> None:
        self.cleared: list[str] = []
        self.counts = {"films": 3, "books": 4}

    async def clear(self, provider_key: str) -> int:
        self.cleared.append(provider_key)
        return self.counts.get(provider_key, 0)


def _provider(key: str) -> InMemoryEnrichmentProvider:
    return InMemoryEnrichmentProvider(
        ProviderInfo(
            key=key, label=key, kinds=(RecordKind(key="thing", label="Things"),)
        ),
        {"thing": {}},
    )


def _use_case(
    cache: _Cache, *, guard: InMemoryAccessGuard | None = None
) -> ClearSourceCache:
    return ClearSourceCache(
        guard or InMemoryAccessGuard(),
        ProviderRegistry([_provider("films"), _provider("books")]),
        cache,
    )


async def test_one_source_is_cleared_and_the_count_is_its_own() -> None:
    """Only the named source is touched."""
    cache = _Cache()

    result = await _use_case(cache).handle(
        ClearSourceCacheCommand(provider="films"), ADMIN
    )

    assert cache.cleared == ["films"]
    assert result == ClearedSourceCache(entries=3, sources=1)


async def test_every_source_is_cleared_when_none_is_named() -> None:
    """Turned on or not: the cache outlives the setting, so it is cleared too."""
    cache = _Cache()

    result = await _use_case(cache).handle(ClearSourceCacheCommand(), ADMIN)

    assert cache.cleared == ["books", "films"]
    assert result == ClearedSourceCache(entries=7, sources=2)


async def test_an_unknown_source_is_refused_and_nothing_is_cleared() -> None:
    """A mistyped key does not wipe anything."""
    cache = _Cache()

    with pytest.raises(UnknownProviderError):
        await _use_case(cache).handle(ClearSourceCacheCommand(provider="gone"), ADMIN)

    assert cache.cleared == []


async def test_it_needs_the_permission_to_clear_a_source_cache() -> None:
    """Refused without it, and nothing is cleared."""
    cache = _Cache()

    with pytest.raises(ForbiddenError):
        await _use_case(cache, guard=InMemoryAccessGuard(deny=True)).handle(
            ClearSourceCacheCommand(), ADMIN
        )

    assert cache.cleared == []
    assert ClearSourceCache.access == Requires(EnrichmentPermission.CACHE_CLEAR)
