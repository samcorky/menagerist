from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.modules.graph.domain.area import Area
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class ListAreasQuery:
    """Request for the caller's areas."""


class ListAreas(QueryHandler[GraphRepos, ListAreasQuery, list["Area"]]):
    """The caller's saved areas, by name."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_READ)

    async def _handle(self, query: ListAreasQuery, actor: Actor) -> list[Area]:
        """Return every one of them."""
        assert self._repos.areas is not None  # both builders supply one
        return await self._repos.areas.list(scope=self.scope(actor))
