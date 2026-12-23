import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.record_history import record_type_restored
from app.modules.graph.application.type_scope import owner_scope
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.errors import (
    EdgeTypeDeletedError,
    EdgeTypeNotFoundError,
    EdgeTypeSlugConflictError,
)
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class RestoreEdgeTypeCommand:
    """Request to bring a deleted connection type back."""

    edge_type_id: uuid.UUID
    # Set by the undo of its deletion: the run and the entry it puts back.
    run_id: uuid.UUID | None = None
    undoes: uuid.UUID | None = None


class RestoreEdgeType(
    CommandHandler[GraphUnitOfWork, RestoreEdgeTypeCommand, EdgeType]
):
    """Clear a connection type's deletion mark, keeping it as it was."""

    access: ClassVar[Access] = Content(GraphPermission.DELETE_EDGE_TYPE)

    async def _handle(self, command: RestoreEdgeTypeCommand, actor: Actor) -> EdgeType:
        """Restore the type and commit.

        Raises:
            EdgeTypeNotFoundError: If it is not one of the caller's deleted types.
            EdgeTypeSlugConflictError: If a live type has taken its slug since.
            EdgeTypeDeletedError: If its parent type has been deleted since.
        """
        async with self._uow as repos:
            edge_type = await repos.edge_types.get_deleted(
                command.edge_type_id, scope=self.scope(actor)
            )
            if edge_type is None:
                raise EdgeTypeNotFoundError(
                    f"Edge type {command.edge_type_id} not found"
                )
            scope = owner_scope(edge_type.owner_id)
            if await repos.edge_types.get_by_slug(str(edge_type.slug), scope=scope):
                raise EdgeTypeSlugConflictError(
                    f"Another connection type already uses the slug '{edge_type.slug}'"
                )
            if (
                edge_type.parent is not None
                and await repos.edge_types.get_by_slug(edge_type.parent, scope=scope)
                is None
            ):
                raise EdgeTypeDeletedError(
                    f"Its parent type '{edge_type.parent}' has been deleted"
                )
            edge_type.restore()
            await repos.edge_types.save(edge_type)
            await record_type_restored(
                repos, edge_type, actor, run_id=command.run_id, undoes=command.undoes
            )
            await self._uow.commit()
        logger.info("edge type restored", edge_type_id=command.edge_type_id)
        return edge_type
