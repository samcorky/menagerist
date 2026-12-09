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
class RestoreMatchCommand:
    """Request to take back ruling a record out for an item."""

    item_id: uuid.UUID
    rejection_id: uuid.UUID


class RestoreMatch(CommandHandler[EnrichmentUnitOfWork, RestoreMatchCommand, None]):
    """Let a record ruled out for an item be offered and matched again.

    Restoring a rejection that is already gone is not an error.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_WRITE)

    def __init__(
        self, uow: EnrichmentUnitOfWork, guard: AccessGuard, item_types: ItemTypes
    ) -> None:
        super().__init__(uow, guard)
        self._item_types = item_types

    async def _handle(self, command: RestoreMatchCommand, actor: Actor) -> None:
        """Delete the rejection, if there is one, and commit."""
        scope = self.scope(actor)
        if await self._item_types.of_item(command.item_id, scope=scope) is None:
            raise ItemNotFoundError(f"Item {command.item_id} not found")
        async with self._uow as repos:
            ruled_out = await repos.rejections.list_for_item(
                command.item_id, scope=scope
            )
            rejection = next(
                (r for r in ruled_out if r.id == command.rejection_id), None
            )
            if rejection is not None:
                await repos.rejections.remove(rejection)
                await self._uow.commit()
        logger.debug("match restored", item_id=command.item_id)
