import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.type_sources import own_or_inherited
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import ItemNotFoundError, UnknownProviderError

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.domain.provider import DataNotice
from app.modules.enrichment.ports.item_fields import ItemValues  # noqa: TC001
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.provider import ProviderInfo
    from app.modules.enrichment.domain.review import ItemSnapshot
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class ListItemSourcesQuery:
    """Request for the sources that can enrich one item."""

    item_id: uuid.UUID


@dataclass(frozen=True, kw_only=True)
class ItemSource:
    """A source that can enrich the item, and the record it is matched to, if any."""

    provider: str
    provider_label: str
    kind: str
    kind_label: str
    link: EnrichmentLink | None
    attribution: str | None
    search_hint: str | None
    # The names of the item's fields that still hold what this source gave.
    gave: tuple[str, ...] = ()
    # The keys of those fields, in the same order, to take one back by.
    gave_keys: tuple[str, ...] = ()
    # What the source asks to be shown beside the matched record's data, if anything.
    notice: DataNotice | None = None


class ListItemSources(
    QueryHandler[EnrichmentRepos, ListItemSourcesQuery, list[ItemSource]]
):
    """List what the Enrich button offers for an item: empty means no button.

    The type of the item decides, or its parent when the type has set none. A source
    an administrator has not turned on is left out, and so is one this server no
    longer has; a link already made stays in the store.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_READ)

    def __init__(
        self,
        repos: EnrichmentRepos,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        item_types: ItemTypes,
        item_values: ItemValues,
    ) -> None:
        super().__init__(repos, guard)
        self._registry = registry
        self._settings = settings
        self._item_types = item_types
        self._item_values = item_values

    async def _handle(
        self, query: ListItemSourcesQuery, actor: Actor
    ) -> list[ItemSource]:
        """Return the usable sources of the item, each with the link it has."""
        scope = self.scope(actor)
        item = await self._item_types.of_item(query.item_id, scope=scope)
        if item is None:
            raise ItemNotFoundError(f"Item {query.item_id} not found")
        if item.type is None:
            return []
        sources = await own_or_inherited(self._repos, item.type, scope)
        links = {
            link.provider: link
            for link in await self._repos.links.list_for_item(
                query.item_id, scope=scope
            )
        }
        snapshot = (
            await self._item_values.get(query.item_id, scope=scope) if links else None
        )
        offered: list[ItemSource] = []
        for source in sources:
            try:
                provider = self._registry.get(source.provider)
            except UnknownProviderError:
                continue
            kind = provider.info.kind(source.kind)
            if kind is None or not await self._settings.is_enabled(source.provider):
                continue
            offered.append(
                ItemSource(
                    provider=source.provider,
                    provider_label=provider.info.label,
                    kind=source.kind,
                    kind_label=kind.label,
                    link=links.get(source.provider),
                    attribution=provider.info.attribution,
                    search_hint=provider.info.search_hint,
                    gave=_gave(links.get(source.provider), snapshot),
                    gave_keys=_gave_keys(links.get(source.provider), snapshot),
                    notice=_notice(provider.info, links.get(source.provider)),
                )
            )
        return offered


def _notice(info: ProviderInfo, link: EnrichmentLink | None) -> DataNotice | None:
    return None if link is None else info.notice_for(link.kind, link.external_id)


def _gave_keys(
    link: EnrichmentLink | None, item: ItemSnapshot | None
) -> tuple[str, ...]:
    if link is None or item is None:
        return ()
    return tuple(link.gave(item))


def _gave(link: EnrichmentLink | None, item: ItemSnapshot | None) -> tuple[str, ...]:
    if item is None:
        return ()
    return tuple(item.fields[key].label for key in _gave_keys(link, item))
