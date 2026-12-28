import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.record_link_history import record_link
from app.modules.enrichment.application.type_sources import kind_for_item
from app.modules.enrichment.domain import link_history
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.link_history import Origin

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class LinkItemCommand:
    """Request to match an item to one record at a source."""

    item_id: uuid.UUID
    provider: str
    external_id: str


class LinkItem(CommandHandler[EnrichmentUnitOfWork, LinkItemCommand, EnrichmentLink]):
    """Remember which record at a source an item is, so later enrichment skips search.

    The record is fetched first, so an id the source does not have is refused and a
    merged record is stored under the id it now has. Nothing is written to the item.
    An item already matched to that source has to be unlinked first. Choosing a
    record the person ruled out for the item takes that rejection back.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_WRITE)

    def __init__(
        self,
        uow: EnrichmentUnitOfWork,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        item_types: ItemTypes,
    ) -> None:
        super().__init__(uow, guard)
        self._registry = registry
        self._settings = settings
        self._item_types = item_types

    async def _handle(self, command: LinkItemCommand, actor: Actor) -> EnrichmentLink:
        """Fetch the record, store the link and commit."""
        scope = self.scope(actor)
        async with self._uow as repos:
            kind = await kind_for_item(
                repos, self._item_types, command.item_id, command.provider, scope
            )
            provider = await self._registry.require_enabled(
                self._settings, command.provider
            )
            record = await provider.fetch(kind, command.external_id)
            link = EnrichmentLink.create(
                actor.id,
                command.item_id,
                command.provider,
                kind,
                record.external_id,
                {},
            )
            link.know(record.identifiers)
            link.see_picture(record.image)
            if provider.info.storage_allowed:
                link.keep(record)
            await repos.links.add(link)
            await record_link(
                repos, actor, link_history.added(link, Origin(cause="edit"))
            )
            # Choosing a record after ruling it out takes the rejection back.
            ruled_out = await repos.rejections.get(
                command.item_id, command.provider, record.external_id, scope=scope
            )
            if ruled_out is not None:
                await repos.rejections.remove(ruled_out)
            await self._uow.commit()
        logger.debug("item linked", item_id=command.item_id, provider=command.provider)
        return link
