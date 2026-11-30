import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.type_sources import TypeSourceView, view_of
from app.modules.enrichment.domain.errors import TypeNotFoundError

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class GetTypeSourcesQuery:
    """Request for the sources a type itself is enriched from."""

    type_id: uuid.UUID


class GetTypeSources(
    QueryHandler[EnrichmentRepos, GetTypeSourcesQuery, list[TypeSourceView]]
):
    """List a type's own sources, each with whether its provider is turned on."""

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_READ)

    def __init__(
        self,
        repos: EnrichmentRepos,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        item_types: ItemTypes,
    ) -> None:
        super().__init__(repos, guard)
        self._registry = registry
        self._settings = settings
        self._item_types = item_types

    async def _handle(
        self, query: GetTypeSourcesQuery, actor: Actor
    ) -> list[TypeSourceView]:
        """Return the sources the type set itself, not its parent ones."""
        scope = self.scope(actor)
        if await self._item_types.get(query.type_id, scope=scope) is None:
            raise TypeNotFoundError(f"Item type {query.type_id} not found")
        sources = await self._repos.type_sources.list_for_type(
            query.type_id, scope=scope
        )
        return [await view_of(s, self._registry, self._settings) for s in sources]
