import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.views.application.permissions import ViewPermission
from app.modules.views.domain.errors import InvalidViewError, ViewNotFoundError
from app.modules.views.domain.view import View
from app.modules.views.domain.view_warning import ViewWarning
from app.modules.views.ports.filter_checker import FilterChecker  # noqa: TC001
from app.modules.views.ports.unit_of_work import ViewsRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.slug_rules import is_uuid_shaped

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class GetViewQuery:
    """Request to fetch a single view by id, as text or not, or by slug."""

    id_or_slug: uuid.UUID | str


@dataclass(kw_only=True, frozen=True)
class CheckedView:
    """A view with the parts of its filter that no longer apply."""

    view: View
    warnings: tuple[ViewWarning, ...] = ()


class GetView(QueryHandler[ViewsRepos, GetViewQuery, CheckedView]):
    """Fetch one of the caller's views and check that its filter still applies."""

    access: ClassVar[Access] = Content(ViewPermission.VIEW_READ)

    def __init__(
        self, repos: ViewsRepos, guard: AccessGuard, checker: FilterChecker
    ) -> None:
        super().__init__(repos, guard)
        self._checker = checker

    async def _handle(self, query: GetViewQuery, actor: Actor) -> CheckedView:
        """Return the view, or raise `ViewNotFoundError` if missing."""
        scope = self.scope(actor)
        wanted = str(query.id_or_slug)
        # A slug never looks like an id, so the two cannot be confused.
        if is_uuid_shaped(wanted):
            view = await self._repos.views.get(uuid.UUID(wanted), scope=scope)
        else:
            view = await self._repos.views.get_by_slug(wanted, scope=scope)
        if view is None:
            raise ViewNotFoundError(f"View {query.id_or_slug} not found")
        self._guard.assert_can_view(actor, view.owner_id)
        logger.debug("view fetched", view_id=view.id)
        if view.filter is None:
            return CheckedView(view=view)
        try:
            warnings = await self._checker.check(view.filter, scope)
        except InvalidViewError as exc:
            # No longer valid, for example since a field changed: it says so.
            warnings = [ViewWarning(path="", message=str(exc))]
        return CheckedView(view=view, warnings=tuple(warnings))
