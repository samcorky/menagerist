import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.ports.item_types import ItemTypes
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter


@dataclass(kw_only=True)
class ListSourcePicturesQuery:
    """Request for the source pictures of a page of items."""

    item_ids: Sequence[uuid.UUID]


@dataclass(frozen=True, kw_only=True)
class SourcePictureRef:
    """The picture a source offers for an item's matched record."""

    provider: str
    ref: str


class ListSourcePictures(
    QueryHandler[
        EnrichmentRepos, ListSourcePicturesQuery, dict[uuid.UUID, SourcePictureRef]
    ]
):
    """Pick, for each item, the picture of the first turned-on source that has one.

    The whole page is read together. Sources are taken in the order the item's type
    lists them (its parent's when it lists none), and any it does not list after
    those, by key. A source that is off or no longer exists is skipped, and an item
    with none is left out. Nothing is fetched: the reference was kept when the item
    was matched.
    """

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
        self._item_types = item_types
        self._registry = registry
        self._settings = settings

    async def _handle(
        self, query: ListSourcePicturesQuery, actor: Actor
    ) -> dict[uuid.UUID, SourcePictureRef]:
        if not query.item_ids:
            return {}
        on = {p.info.key for p in await self._registry.enabled(self._settings)}
        scope = self.scope(actor)
        pictured = await self._repos.links.list_pictured(query.item_ids, scope=scope)
        offered = {
            item_id: [
                SourcePictureRef(provider=link.provider, ref=link.image)
                for link in links
                if link.provider in on and link.image
            ]
            for item_id, links in pictured.items()
        }
        # The type only matters where there is more than one picture to choose from.
        several = [item_id for item_id, found in offered.items() if len(found) > 1]
        order = await self._orders(several, scope)
        return {
            item_id: min(found, key=lambda p: _rank(order.get(item_id, ()), p.provider))
            for item_id, found in offered.items()
            if found
        }

    async def _orders(
        self, item_ids: Sequence[uuid.UUID], scope: ContentFilter
    ) -> dict[uuid.UUID, tuple[str, ...]]:
        """The providers each item's type lists, in its order."""
        if not item_ids:
            return {}
        lineages = await self._item_types.lineages(item_ids, scope=scope)
        sources = await self._repos.type_sources.list_for_types(
            list({type_id for line in lineages.values() for type_id in line}),
            scope=scope,
        )
        return {
            item_id: next(
                (
                    tuple(source.provider for source in sources[type_id])
                    for type_id in line
                    if sources.get(type_id)
                ),
                (),
            )
            for item_id, line in lineages.items()
        }


def _rank(order: tuple[str, ...], provider: str) -> tuple[int, str]:
    return (order.index(provider) if provider in order else len(order), provider)
