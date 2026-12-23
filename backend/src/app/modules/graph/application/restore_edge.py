import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application.list_deleted_edges import connection_end
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.record_history import record_connected
from app.modules.graph.application.type_scope import owner_scope
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.errors import (
    ConnectionEndMissingError,
    EdgeNotFoundError,
    EdgeTypeDeletedError,
)
from app.modules.graph.domain.history import ChangeCause
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class RestoreEdgeCommand:
    """Request to bring a removed connection back."""

    edge_id: uuid.UUID
    # Set by an undo of a removal: why, which run and which entry it puts back.
    cause: ChangeCause = ChangeCause.EDIT
    run_id: uuid.UUID | None = None
    undoes: uuid.UUID | None = None


class RestoreEdge(CommandHandler[GraphUnitOfWork, RestoreEdgeCommand, Edge]):
    """Clear a connection's deletion mark, keeping its details as they were."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_WRITE)

    async def _handle(self, command: RestoreEdgeCommand, actor: Actor) -> Edge:
        """Restore the connection and commit.

        Raises:
            EdgeNotFoundError: If it is not one of the caller's removed connections.
            ConnectionEndMissingError: If an item it joins is deleted or gone.
            EdgeTypeDeletedError: If its connection type has been deleted since.
        """
        scope = self.scope(actor)
        async with self._uow as repos:
            edge = await repos.edges.get_deleted(command.edge_id, scope=scope)
            if edge is None:
                raise EdgeNotFoundError(f"Edge {command.edge_id} not found")
            self._guard.assert_can_delete(actor, edge.owner_id)
            for node_id in (edge.source_id, edge.target_id):
                end = await connection_end(repos, node_id, scope)
                if end.deleted:
                    raise ConnectionEndMissingError(
                        "An item this connection joined no longer exists."
                        if end.name is None
                        else f"Restore the item '{end.name}' first."
                    )
            if (
                await repos.edge_types.get_by_slug(
                    edge.type, scope=owner_scope(edge.owner_id)
                )
                is None
            ):
                raise EdgeTypeDeletedError(
                    f"The connection type '{edge.type}' has been deleted. "
                    + "Create a connection type with that slug, then try again."
                )
            edge.restore()
            await repos.edges.save(edge)
            await record_connected(
                repos,
                edge,
                actor,
                cause=command.cause,
                run_id=command.run_id,
                undoes=command.undoes,
            )
            await self._uow.commit()
        logger.info("edge restored", edge_id=command.edge_id)
        return edge
