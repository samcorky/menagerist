import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application.edge_type_view import shown
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.errors import EdgeTypeNotFoundError

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.graph.ports.choice_list_source import ChoiceListSource  # noqa: TC001
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class GetEdgeTypeQuery:
    """Request to retrieve a single edge type."""

    edge_type_id: uuid.UUID


class GetEdgeType(QueryHandler[GraphRepos, GetEdgeTypeQuery, EdgeType]):
    """Retrieve a single edge type by id."""

    access: ClassVar[Access] = Content(GraphPermission.TYPE_READ)

    def __init__(
        self,
        repos: GraphRepos,
        guard: AccessGuard,
        choice_lists: ChoiceListSource | None = None,
    ) -> None:
        super().__init__(repos, guard)
        self._choice_lists = choice_lists

    async def _handle(self, query: GetEdgeTypeQuery, actor: Actor) -> EdgeType:
        """Return the edge type or raise EdgeTypeNotFoundError."""
        edge_type = await self._repos.edge_types.get(
            query.edge_type_id, scope=self.scope(actor)
        )
        if edge_type is None:
            raise EdgeTypeNotFoundError(f"Edge type {query.edge_type_id} not found")
        logger.debug("edge type fetched", edge_type_id=query.edge_type_id)
        return await shown(
            self._repos, edge_type, self._choice_lists, scope=self.scope(actor)
        )
