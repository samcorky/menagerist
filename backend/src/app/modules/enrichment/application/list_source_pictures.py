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
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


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

    One read for the whole page. Sources are taken in the order of their keys, a
    source that is off or no longer exists is skipped, and an item with none is left
    out. Nothing is fetched: the reference was kept when the item was matched.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_READ)

    def __init__(
        self,
        repos: EnrichmentRepos,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
    ) -> None:
        super().__init__(repos, guard)
        self._registry = registry
        self._settings = settings

    async def _handle(
        self, query: ListSourcePicturesQuery, actor: Actor
    ) -> dict[uuid.UUID, SourcePictureRef]:
        if not query.item_ids:
            return {}
        on = {p.info.key for p in await self._registry.enabled(self._settings)}
        pictured = await self._repos.links.list_pictured(
            query.item_ids, scope=self.scope(actor)
        )
        found: dict[uuid.UUID, SourcePictureRef] = {}
        for item_id, links in pictured.items():
            for link in links:
                if link.provider in on and link.image:
                    found[item_id] = SourcePictureRef(
                        provider=link.provider, ref=link.image
                    )
                    break
        return found
