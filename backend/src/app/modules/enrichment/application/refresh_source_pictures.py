import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderBusyError,
    ProviderUnavailableError,
)

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import NotFoundError

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class RefreshSourcePicturesCommand:
    """Request to fill in the pictures an item's matches offer."""

    item_id: uuid.UUID


class RefreshSourcePictures(
    CommandHandler[EnrichmentUnitOfWork, RefreshSourcePicturesCommand, int]
):
    """Remember the picture of each of an item's matches that has none kept yet.

    A match made before pictures were remembered has none, so a card could not show
    one. The record is read from the source (cached there), and the reference it gives
    is kept; nothing the client sends is trusted. A source that is off, gone, or
    unable to answer is skipped without error, since this runs as a page opens.
    Returns how many matches gained a picture.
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

    async def _handle(self, command: RefreshSourcePicturesCommand, actor: Actor) -> int:
        """Fill in what is missing and commit; return how many were filled."""
        scope = self.scope(actor)
        if await self._item_types.of_item(command.item_id, scope=scope) is None:
            raise ItemNotFoundError(f"Item {command.item_id} not found")
        enabled = {p.info.key: p for p in await self._registry.enabled(self._settings)}
        changed = 0
        async with self._uow as repos:
            for link in await repos.links.list_for_item(command.item_id, scope=scope):
                provider = enabled.get(link.provider)
                if link.image or provider is None:
                    continue
                try:
                    record = await provider.fetch(link.kind, link.external_id)
                except NotFoundError, ProviderUnavailableError, ProviderBusyError:
                    continue
                before = link.updated_at
                if provider.info.storage_allowed:
                    link.keep(record)
                if record.image:
                    link.see_picture(record.image)
                    changed += 1
                if link.updated_at != before:
                    await repos.links.save(link)
            await self._uow.commit()
        return changed
