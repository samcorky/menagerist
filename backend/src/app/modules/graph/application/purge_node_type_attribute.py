import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.purged_attributes import purged_attributes
from app.modules.graph.application.record_history import record_type, recording_item
from app.modules.graph.application.type_scope import owner_scope
from app.modules.graph.domain.errors import NodeTypeNotFoundError
from app.modules.graph.domain.history import ChangeCause, HistoryKind
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()

_PAGE_SIZE = 100


@dataclass(kw_only=True)
class PurgeNodeTypeAttributeCommand:
    """Request to permanently remove an attribute key from every node of a type."""

    node_type_id: uuid.UUID
    key: str
    sub_key: str | None = None


class PurgeNodeTypeAttribute(
    CommandHandler[GraphUnitOfWork, PurgeNodeTypeAttributeCommand, None]
):
    """Remove an attribute key from every node of a node type (its owner only).

    The purge spans every person's items.

    With `sub_key`, `key` names a group (array-of-objects) property and only
    `sub_key` is removed from each row, leaving the rest of the row and the
    array itself in place.

    Each node is saved through the unit of work, so `updated_at` (and therefore
    the ETag) changes and a client holding a stale copy gets a 412 on its next
    save instead of writing the purged value back.
    """

    access: ClassVar[Access] = Content(GraphPermission.PURGE_NODE_TYPE_ATTRIBUTE)

    async def _handle(
        self, command: PurgeNodeTypeAttributeCommand, actor: Actor
    ) -> None:
        """Purge the key; the count is logged, not returned (it spans every person)."""
        purged = 0
        async with self._uow as repos:
            node_type = await repos.node_types.get(
                command.node_type_id, scope=self.scope(actor)
            )
            if node_type is None:
                raise NodeTypeNotFoundError(
                    f"NodeType {command.node_type_id} not found"
                )
            slug = str(node_type.slug)
            after: uuid.UUID | None = None
            run_id = uuid.uuid7()
            while page := await repos.nodes.list_with_attribute(
                slug,
                command.key,
                scope=owner_scope(node_type.owner_id),
                sub_key=command.sub_key,
                after=after,
                limit=_PAGE_SIZE,
            ):
                for node in page:
                    async with recording_item(
                        repos, node, actor, cause=ChangeCause.SYSTEM, run_id=run_id
                    ):
                        node.update(
                            attributes=purged_attributes(
                                node.attributes, command.key, command.sub_key
                            )
                        )
                        await repos.nodes.save(node)
                purged += len(page)
                after = page[-1].id
            await record_type(
                repos,
                node_type,
                HistoryKind.TYPE_PURGED,
                actor,
                {
                    "purged": {
                        "new": ".".join(filter(None, (command.key, command.sub_key)))
                    }
                },
                run_id=run_id,
            )
            await self._uow.commit()
        logger.info(
            "node type attribute purged",
            node_type_id=command.node_type_id,
            key=command.key,
            sub_key=command.sub_key,
            purged=purged,
        )
