import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application.edge_type_parent import (
    check_edge_type_has_no_subtypes,
)
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.record_history import record_type_deleted
from app.modules.graph.application.type_scope import owner_scope
from app.modules.graph.domain.errors import EdgeTypeInUseError, EdgeTypeNotFoundError
from app.modules.graph.domain.history import ChangeCause
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class DeleteEdgeTypeCommand:
    """Request to soft-delete an edge type."""

    edge_type_id: uuid.UUID
    # Set by an undo: why, and which entry it puts back.
    cause: ChangeCause = ChangeCause.EDIT
    undoes: uuid.UUID | None = None


class DeleteEdgeType(CommandHandler[GraphUnitOfWork, DeleteEdgeTypeCommand, None]):
    """Soft-delete an edge type (its owner only).

    The in-use check covers only the owner's connections.
    """

    access: ClassVar[Access] = Content(GraphPermission.DELETE_EDGE_TYPE)

    async def _handle(self, command: DeleteEdgeTypeCommand, actor: Actor) -> None:
        """Soft-delete the edge type or raise EdgeTypeNotFoundError."""
        async with self._uow as repos:
            edge_type = await repos.edge_types.get(
                command.edge_type_id, scope=self.scope(actor)
            )
            if edge_type is None:
                raise EdgeTypeNotFoundError(
                    f"Edge type {command.edge_type_id} not found"
                )
            if await repos.edges.has_edges_of_type(
                str(edge_type.slug), scope=owner_scope(edge_type.owner_id)
            ):
                raise EdgeTypeInUseError(
                    f"Edge type '{edge_type.slug}' "
                    + "is still used by one or more connections"
                )

            await check_edge_type_has_no_subtypes(
                repos, edge_type, scope=owner_scope(edge_type.owner_id)
            )
            edge_type.soft_delete()
            await repos.edge_types.save(edge_type)
            await record_type_deleted(
                repos,
                edge_type,
                actor,
                cause=command.cause,
                run_id=uuid.uuid7(),
                undoes=command.undoes,
            )
            await self._uow.commit()
        logger.info("edge type deleted", edge_type_id=command.edge_type_id)
