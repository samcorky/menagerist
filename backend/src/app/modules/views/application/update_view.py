import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

import structlog

from app.modules.views.application.permissions import ViewPermission
from app.modules.views.application.view_rules import (
    ensure_setup_is_usable,
    ensure_slug_is_free,
    explicit_slug,
    free_slug,
)
from app.modules.views.domain.errors import InvalidViewError, ViewNotFoundError
from app.modules.views.domain.view import View, ViewKind
from app.modules.views.ports.filter_checker import FilterChecker  # noqa: TC001
from app.modules.views.ports.unit_of_work import ViewsUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.modules.views.ports.view_repository import ViewRepository
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()


@dataclass(kw_only=True)
class UpdateViewCommand:
    """Request to change a view's name, slug or setup; `None` leaves one alone.

    `slug` sets the slug; `regenerate_slug` rebuilds it from the (new) name. The two
    are exclusive. A `setup` replaces the whole of the last one and needs its `kind`,
    which has to be the view's own.
    """

    view_id: uuid.UUID
    name: str | None = None
    slug: str | None = None
    regenerate_slug: bool = False
    kind: ViewKind | None = None
    setup: dict[str, Any] | None = None


class UpdateView(CommandHandler[ViewsUnitOfWork, UpdateViewCommand, View]):
    """Update one of the caller's views."""

    access: ClassVar[Access] = Content(ViewPermission.VIEW_WRITE)

    def __init__(
        self, uow: ViewsUnitOfWork, guard: AccessGuard, checker: FilterChecker
    ) -> None:
        super().__init__(uow, guard)
        self._checker = checker

    async def _handle(self, command: UpdateViewCommand, actor: Actor) -> View:
        """Apply `command`'s changes to the view and commit.

        Raises:
            ViewNotFoundError: If the view does not exist or is deleted.
            InvalidViewError: If the name, slug or setup is unusable, the setup is for
                another kind, or both `slug` and `regenerate_slug` are given.
            ConflictError: If the slug belongs to another live view of the actor.
        """
        if command.slug is not None and command.regenerate_slug:
            raise InvalidViewError("Give either a slug or regenerate_slug.")
        scope = self.scope(actor)
        async with self._uow as repos:
            view = await repos.views.get(command.view_id, scope=scope)
            if view is None:
                raise ViewNotFoundError(f"View {command.view_id} not found")
            self._guard.assert_can_modify(actor, view.owner_id)
            if command.setup is not None:
                await ensure_setup_is_usable(command.setup, self._checker, scope)
            with view.changing():
                await self._apply(repos.views, view, command, scope)
            await repos.views.save(view)
            await self._uow.commit()
        logger.info("view updated", view_id=view.id)
        return view

    @staticmethod
    async def _apply(
        views: ViewRepository,
        view: View,
        command: UpdateViewCommand,
        scope: ContentFilter,
    ) -> None:
        """Make the changes `command` asks for, the slug after the name."""
        if command.name is not None:
            view.rename(command.name)
        if command.setup is not None:
            view.replace_setup(command.kind or view.kind, command.setup)
        if command.regenerate_slug:
            view.rename_slug(
                await free_slug(views, view.name, scope, excluding=view.id)
            )
        elif command.slug is not None:
            wanted = explicit_slug(command.slug)
            await ensure_slug_is_free(views, wanted, scope, excluding=view.id)
            view.rename_slug(wanted)
