import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application.parent_type import check_has_no_subtypes
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.record_history import record_type_deleted
from app.modules.graph.application.type_scope import owner_scope
from app.modules.graph.domain.errors import NodeTypeInUseError, NodeTypeNotFoundError
from app.modules.graph.domain.history import ChangeCause
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class DeleteUnusedNodeTypeCommand:
    """Request to soft-delete a node type only if no item uses it."""

    node_type_id: uuid.UUID
    # Set by an undo: why, which run and which entry it puts back.
    cause: ChangeCause = ChangeCause.EDIT
    run_id: uuid.UUID | None = None
    undoes: uuid.UUID | None = None


class DeleteUnusedNodeType(
    CommandHandler[GraphUnitOfWork, DeleteUnusedNodeTypeCommand, None]
):
    """Soft-delete an item type that nothing uses (for example-pack removal).

    The in-use check covers the owner's items and shares one transaction with
    the delete. The type row is locked first, and item writes hold it too, so an
    item cannot be added to the type between the check and the delete. Unlike
    `DeleteNodeType` this never clears the type on anyone's items.
    """

    access: ClassVar[Access] = Content(GraphPermission.DELETE_NODE_TYPE)

    async def _handle(self, command: DeleteUnusedNodeTypeCommand, actor: Actor) -> None:
        """Delete the type or raise `NodeTypeInUseError` / `NodeTypeNotFoundError`."""
        async with self._uow as repos:
            node_type = await repos.node_types.get_for_removal(
                command.node_type_id, scope=self.scope(actor)
            )
            if node_type is None:
                raise NodeTypeNotFoundError(
                    f"NodeType {command.node_type_id} not found"
                )
            await check_has_no_subtypes(
                repos, node_type, scope=owner_scope(node_type.owner_id)
            )
            in_use = await repos.nodes.list(
                scope=owner_scope(node_type.owner_id),
                after=None,
                limit=1,
                type=str(node_type.slug),
            )
            if in_use:
                raise NodeTypeInUseError(
                    f"Item type '{node_type.slug}' is still used by one or more items"
                )
            node_type.soft_delete()
            await repos.node_types.save(node_type)
            await record_type_deleted(
                repos,
                node_type,
                actor,
                cause=command.cause,
                run_id=command.run_id,
                undoes=command.undoes,
            )
            await self._uow.commit()
        logger.info("unused node type deleted", node_type_id=command.node_type_id)
