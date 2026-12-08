from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.ports.source_cache import SourceCache  # noqa: TC001
from app.shared_kernel.access import Access, Requires
from app.shared_kernel.access_guard import AccessGuard  # noqa: TC001
from app.shared_kernel.cqrs import UseCase

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class ClearSourceCacheCommand:
    """Request to forget one source's cached lookups, or every source's."""

    provider: str | None = None


@dataclass(frozen=True, kw_only=True)
class ClearedSourceCache:
    """How many cached lookups were forgotten, and across how many sources."""

    entries: int
    sources: int


class ClearSourceCache(UseCase[ClearSourceCacheCommand, ClearedSourceCache]):
    """Forget the lookups kept for one source, or for all of them.

    Clearing is never needed for correctness (entries expire, and their keys include a
    mapping version); it is for "I changed a setting" or "a source corrected a record".
    A source that is turned off can still be cleared, so its old answers do not wait to
    expire. Only a count is returned: what was cached is never listed.
    """

    access: ClassVar[Access] = Requires(EnrichmentPermission.CACHE_CLEAR)

    def __init__(
        self, guard: AccessGuard, registry: ProviderRegistry, cache: SourceCache
    ) -> None:
        """Initialise with the guard, the sources and the cache."""
        self._guard = guard
        self._registry = registry
        self._cache = cache

    async def _handle(
        self, request: ClearSourceCacheCommand, actor: Actor
    ) -> ClearedSourceCache:
        """Clear the named source, or every source, and count what went."""
        keys = (
            [p.info.key for p in self._registry.all()]
            if request.provider is None
            else [self._registry.get(request.provider).info.key]
        )
        entries = 0
        for key in keys:
            entries += await self._cache.clear(key)
        return ClearedSourceCache(entries=entries, sources=len(keys))
