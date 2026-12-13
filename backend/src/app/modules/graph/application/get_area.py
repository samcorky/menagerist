import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.domain.area import AreaNotFoundError
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.modules.graph.domain.area import Area
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class GetAreaQuery:
    """Which area."""

    area_id: uuid.UUID


class GetArea(QueryHandler[GraphRepos, GetAreaQuery, "Area"]):
    """One saved area with its outline."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_READ)

    async def _handle(self, query: GetAreaQuery, actor: Actor) -> Area:
        """Return the area or raise AreaNotFoundError."""
        assert self._repos.areas is not None  # both builders supply one
        area = await self._repos.areas.get(query.area_id, scope=self.scope(actor))
        if area is None:
            msg = f"Area {query.area_id} not found"
            raise AreaNotFoundError(msg)
        return area
