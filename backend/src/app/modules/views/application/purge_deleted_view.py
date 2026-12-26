import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.views.application.permissions import ViewPermission
from app.modules.views.domain.errors import ViewNotFoundError
from app.modules.views.ports.unit_of_work import ViewsUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class PurgeDeletedViewCommand:
    """Request to permanently delete a view that is in Recently deleted."""

    view_id: uuid.UUID


class PurgeDeletedView(CommandHandler[ViewsUnitOfWork, PurgeDeletedViewCommand, None]):
    """Permanently delete one of the caller's deleted views.

    A live view, an unknown id and another person's view are all not found.
    """

    access: ClassVar[Access] = Content(ViewPermission.VIEW_PURGE)

    async def _handle(self, command: PurgeDeletedViewCommand, actor: Actor) -> None:
        """Delete the view for good and commit."""
        async with self._uow as repos:
            view = await repos.views.get_deleted(
                command.view_id, scope=self.scope(actor)
            )
            if view is None:
                raise ViewNotFoundError(f"View {command.view_id} not found")
            self._guard.assert_can_delete(actor, view.owner_id)
            await repos.views.purge(view.id)
            await self._uow.commit()
        logger.info("deleted view purged", view_id=command.view_id)
