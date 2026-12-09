import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, System
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class PurgeItemLinksCommand:
    """Request to drop the enrichment links of an item that is being hard-deleted."""

    item_id: uuid.UUID


class PurgeItemLinks(CommandHandler[EnrichmentUnitOfWork, PurgeItemLinksCommand, None]):
    """Remove a purged item's links, as they have no foreign key to it.

    An item in Recently deleted keeps its links, so restoring it keeps the match.
    """

    access: ClassVar[Access] = System()

    async def _handle(self, command: PurgeItemLinksCommand, actor: Actor) -> None:
        """Delete every link of the item and commit."""
        async with self._uow as repos:
            await repos.links.purge_for_item(command.item_id)
            await repos.rejections.purge_for_item(command.item_id)
            await self._uow.commit()
        logger.info("item enrichment links purged", item_id=command.item_id)
