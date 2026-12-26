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
from app.modules.views.domain.view import View, ViewKind
from app.modules.views.ports.filter_checker import FilterChecker  # noqa: TC001
from app.modules.views.ports.unit_of_work import ViewsUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class CreateViewCommand:
    """Request to save a view; the slug is derived from the name if omitted."""

    name: str
    kind: ViewKind
    setup: dict[str, Any]
    slug: str | None = None


class CreateView(CommandHandler[ViewsUnitOfWork, CreateViewCommand, View]):
    """Save a new view for the acting person."""

    access: ClassVar[Access] = Content(ViewPermission.VIEW_WRITE)

    def __init__(
        self, uow: ViewsUnitOfWork, guard: AccessGuard, checker: FilterChecker
    ) -> None:
        super().__init__(uow, guard)
        self._checker = checker

    async def _handle(self, command: CreateViewCommand, actor: Actor) -> View:
        """Create a view from `command` and commit it.

        Raises:
            InvalidViewError: If the name, an explicit slug or the setup is unusable.
            ConflictError: If an explicit slug belongs to a live view of the actor.
        """
        # Slugs are unique per owner: only views the actor can see count.
        scope = self.scope(actor)
        await ensure_setup_is_usable(command.setup, self._checker, scope)
        async with self._uow as repos:
            if command.slug is None:
                slug = await free_slug(repos.views, command.name, scope)
            else:
                slug = explicit_slug(command.slug)
                await ensure_slug_is_free(repos.views, slug, scope)
            view = View.create(
                name=command.name,
                slug=slug,
                owner_id=actor.id,
                kind=command.kind,
                setup=command.setup,
            )
            await repos.views.add(view)
            await self._uow.commit()
        logger.info("view created", view_id=view.id, kind=view.kind)
        return view
