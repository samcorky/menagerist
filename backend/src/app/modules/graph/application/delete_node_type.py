import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application.parent_type import check_has_no_subtypes
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.record_history import record_type_deleted
from app.modules.graph.application.type_scope import owner_scope
from app.modules.graph.domain.errors import NodeTypeNotFoundError
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class DeleteNodeTypeCommand:
    """Request to soft-delete a node type."""

    node_type_id: uuid.UUID


class DeleteNodeType(CommandHandler[GraphUnitOfWork, DeleteNodeTypeCommand, None]):
    """Soft-delete an existing node type (its owner only).

    Clearing the type reaches only the owner's items.
    """

    access: ClassVar[Access] = Content(GraphPermission.DELETE_NODE_TYPE)

    async def _handle(self, command: DeleteNodeTypeCommand, actor: Actor) -> None:
        """Soft-delete the node type identified by `command` and commit."""
        async with self._uow as repos:
            node_type = await repos.node_types.get(
                command.node_type_id, scope=self.scope(actor)
            )
            if node_type is None:
                raise NodeTypeNotFoundError(
                    f"NodeType {command.node_type_id} not found"
                )

            await check_has_no_subtypes(
                repos, node_type, scope=owner_scope(node_type.owner_id)
            )
            node_type.soft_delete()

            await repos.node_types.save(node_type)
            await record_type_deleted(repos, node_type, actor)
            await repos.nodes.clear_type(
                str(node_type.slug), scope=owner_scope(node_type.owner_id)
            )
            await self._uow.commit()
        logger.info("node type deleted", node_type_id=command.node_type_id)
