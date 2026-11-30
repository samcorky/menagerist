import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.domain.errors import ItemNotFoundError

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class UnlinkItemCommand:
    """Request to forget which record at a source an item was matched to."""

    item_id: uuid.UUID
    provider: str


class UnlinkItem(CommandHandler[EnrichmentUnitOfWork, UnlinkItemCommand, None]):
    """Delete an item's link to a source. The item is not changed.

    Unlinking an item with no link is not an error, and works while the source is
    turned off, so a person can always let go of a match.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_WRITE)

    def __init__(
        self, uow: EnrichmentUnitOfWork, guard: AccessGuard, item_types: ItemTypes
    ) -> None:
        super().__init__(uow, guard)
        self._item_types = item_types

    async def _handle(self, command: UnlinkItemCommand, actor: Actor) -> None:
        """Remove the link, if there is one, and commit."""
        scope = self.scope(actor)
        if await self._item_types.of_item(command.item_id, scope=scope) is None:
            raise ItemNotFoundError(f"Item {command.item_id} not found")
        async with self._uow as repos:
            link = await repos.links.get_for_item(
                command.item_id, command.provider, scope=scope
            )
            if link is not None:
                await repos.links.remove(link)
                await self._uow.commit()
        logger.debug(
            "item unlinked", item_id=command.item_id, provider=command.provider
        )
