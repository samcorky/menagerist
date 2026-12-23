import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.record_history import record_type_restored
from app.modules.graph.application.type_scope import owner_scope
from app.modules.graph.domain.errors import (
    NodeTypeDeletedError,
    NodeTypeNotFoundError,
    NodeTypeSlugConflictError,
)
from app.modules.graph.domain.node_type import NodeType
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class RestoreNodeTypeCommand:
    """Request to bring a deleted item type back."""

    node_type_id: uuid.UUID
    # Set by the undo of its deletion: the run shared with the items, and the entry.
    run_id: uuid.UUID | None = None
    undoes: uuid.UUID | None = None


class RestoreNodeType(
    CommandHandler[GraphUnitOfWork, RestoreNodeTypeCommand, NodeType]
):
    """Clear an item type's deletion mark, keeping it as it was.

    Items that lost the type when it was deleted are put back by the undo of that
    deletion, not here.
    """

    access: ClassVar[Access] = Content(GraphPermission.DELETE_NODE_TYPE)

    async def _handle(self, command: RestoreNodeTypeCommand, actor: Actor) -> NodeType:
        """Restore the type and commit.

        Raises:
            NodeTypeNotFoundError: If it is not one of the caller's deleted types.
            NodeTypeSlugConflictError: If a live type has taken its slug since.
            NodeTypeDeletedError: If its parent type has been deleted since.
        """
        async with self._uow as repos:
            node_type = await repos.node_types.get_deleted(
                command.node_type_id, scope=self.scope(actor)
            )
            if node_type is None:
                raise NodeTypeNotFoundError(
                    f"NodeType {command.node_type_id} not found"
                )
            scope = owner_scope(node_type.owner_id)
            if await repos.node_types.get_by_slug(str(node_type.slug), scope=scope):
                raise NodeTypeSlugConflictError(
                    f"Another item type already uses the slug '{node_type.slug}'"
                )
            if (
                node_type.parent is not None
                and await repos.node_types.get_by_slug(node_type.parent, scope=scope)
                is None
            ):
                raise NodeTypeDeletedError(
                    f"Its parent type '{node_type.parent}' has been deleted"
                )
            node_type.restore()
            await repos.node_types.save(node_type)
            await record_type_restored(
                repos, node_type, actor, run_id=command.run_id, undoes=command.undoes
            )
            await self._uow.commit()
        logger.info("node type restored", node_type_id=command.node_type_id)
        return node_type
