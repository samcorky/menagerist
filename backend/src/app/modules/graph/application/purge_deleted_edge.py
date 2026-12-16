import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.domain.errors import EdgeNotFoundError
from app.modules.graph.ports.item_dependents import ItemDependents  # noqa: TC001
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class PurgeDeletedEdgeCommand:
    """Request to permanently delete a connection that has been removed."""

    edge_id: uuid.UUID


class PurgeDeletedEdge(CommandHandler[GraphUnitOfWork, PurgeDeletedEdgeCommand, None]):
    """Permanently delete one of the caller's removed connections.

    A live connection, an unknown id and another person's connection are all not
    found.
    """

    access: ClassVar[Access] = Content(GraphPermission.ITEM_PURGE)

    def __init__(
        self, uow: GraphUnitOfWork, guard: AccessGuard, dependents: ItemDependents
    ) -> None:
        super().__init__(uow, guard)
        self._dependents = dependents

    async def _handle(self, command: PurgeDeletedEdgeCommand, actor: Actor) -> None:
        """Purge the connection and commit."""
        async with self._uow as repos:
            edge = await repos.edges.get_deleted(
                command.edge_id, scope=self.scope(actor)
            )
            if edge is None:
                raise EdgeNotFoundError(f"Edge {command.edge_id} not found")
            self._guard.assert_can_delete(actor, edge.owner_id)
            await self._dependents.purge_for_edges([edge.id])
            await repos.edges.purge(edge.id)
            await self._uow.commit()
        logger.info("deleted edge purged", edge_id=command.edge_id)
