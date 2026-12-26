import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.views.application.permissions import ViewPermission
from app.modules.views.application.view_rules import ensure_slug_is_free
from app.modules.views.domain.errors import ViewNotFoundError
from app.modules.views.domain.view import View
from app.modules.views.ports.unit_of_work import ViewsUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class RestoreViewCommand:
    """Request to bring a deleted view back."""

    view_id: uuid.UUID


class RestoreView(CommandHandler[ViewsUnitOfWork, RestoreViewCommand, View]):
    """Clear a view's deletion mark, leaving it as it was."""

    access: ClassVar[Access] = Content(ViewPermission.VIEW_WRITE)

    async def _handle(self, command: RestoreViewCommand, actor: Actor) -> View:
        """Restore the view and commit.

        Raises:
            ViewNotFoundError: If it is not among the caller's deleted views.
            ConflictError: If a live view of the owner now has its slug.
        """
        async with self._uow as repos:
            scope = self.scope(actor)
            view = await repos.views.get_deleted(command.view_id, scope=scope)
            if view is None:
                raise ViewNotFoundError(f"View {command.view_id} not found")
            self._guard.assert_can_delete(actor, view.owner_id)
            await ensure_slug_is_free(
                repos.views,
                view.slug,
                scope,
                advice=". Rename or delete it, then try again.",
            )
            view.restore()
            await repos.views.save(view)
            await self._uow.commit()
        logger.info("view restored", view_id=command.view_id)
        return view
