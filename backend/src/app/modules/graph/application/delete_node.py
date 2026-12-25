import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.record_history import record_item
from app.modules.graph.domain.errors import NodeNotFoundError
from app.modules.graph.domain.history import ChangeCause, HistoryKind
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class DeleteNodeCommand:
    """Request to soft-delete a node."""

    node_id: uuid.UUID
    # Set by an import or an undo: why, which run and which entry it puts back.
    cause: ChangeCause = ChangeCause.EDIT
    run_id: uuid.UUID | None = None
    undoes: uuid.UUID | None = None


class DeleteNode(CommandHandler[GraphUnitOfWork, DeleteNodeCommand, None]):
    """Soft-delete an existing node."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_WRITE)

    async def _handle(self, command: DeleteNodeCommand, actor: Actor) -> None:
        """Soft-delete the node identified by `command` and commit."""
        async with self._uow as repos:
            node = await repos.nodes.get(command.node_id, scope=self.scope(actor))
            if node is None:
                raise NodeNotFoundError(f"Node {command.node_id} not found")
            self._guard.assert_can_delete(actor, node.owner_id)

            node.soft_delete()

            await repos.nodes.save(node)
            await record_item(
                repos,
                node,
                HistoryKind.ITEM_DELETED,
                actor,
                cause=command.cause,
                run_id=command.run_id,
                undoes=command.undoes,
            )
            await self._uow.commit()
        logger.info("node deleted", node_id=command.node_id)
