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
class DeleteViewCommand:
    """Request to soft-delete a view."""

    view_id: uuid.UUID


class DeleteView(CommandHandler[ViewsUnitOfWork, DeleteViewCommand, None]):
    """Soft-delete a view. What it shows is untouched."""

    access: ClassVar[Access] = Content(ViewPermission.VIEW_WRITE)

    async def _handle(self, command: DeleteViewCommand, actor: Actor) -> None:
        """Soft-delete the view and commit, or raise `ViewNotFoundError`."""
        async with self._uow as repos:
            view = await repos.views.get(command.view_id, scope=self.scope(actor))
            if view is None:
                raise ViewNotFoundError(f"View {command.view_id} not found")
            self._guard.assert_can_delete(actor, view.owner_id)
            view.soft_delete()
            await repos.views.save(view)
            await self._uow.commit()
        logger.info("view deleted", view_id=command.view_id)
