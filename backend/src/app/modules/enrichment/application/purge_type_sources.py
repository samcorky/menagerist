import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, System
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class PurgeTypeSourcesCommand:
    """Request to drop the sources of an item type that is being hard-deleted."""

    type_id: uuid.UUID


class PurgeTypeSources(
    CommandHandler[EnrichmentUnitOfWork, PurgeTypeSourcesCommand, None]
):
    """Remove a purged type's sources, as they have no foreign key to it.

    A type in Recently deleted keeps its sources, so restoring it keeps them.
    """

    access: ClassVar[Access] = System()

    async def _handle(self, command: PurgeTypeSourcesCommand, actor: Actor) -> None:
        """Delete every source of the type and commit."""
        async with self._uow as repos:
            # all-users: system clean-up of a type the retention purge has chosen,
            # and a type id belongs to one owner only.
            await repos.type_sources.remove_for_type(
                command.type_id, scope=ContentFilter.everyone()
            )
            await self._uow.commit()
        logger.info("type enrichment sources purged", type_id=command.type_id)
