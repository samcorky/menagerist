import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.purged_attributes import purged_attributes
from app.modules.graph.application.record_history import (
    record_type,
    recording_connection,
)
from app.modules.graph.application.type_scope import owner_scope
from app.modules.graph.domain.errors import EdgeTypeNotFoundError
from app.modules.graph.domain.history import ChangeCause, HistoryKind
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()

_PAGE_SIZE = 100


@dataclass(kw_only=True)
class PurgeEdgeTypeAttributeCommand:
    """Request to permanently remove an attribute key from every edge of a type."""

    edge_type_id: uuid.UUID
    key: str
    sub_key: str | None = None


class PurgeEdgeTypeAttribute(
    CommandHandler[GraphUnitOfWork, PurgeEdgeTypeAttributeCommand, None]
):
    """Remove an attribute key from every edge of a edge type (its owner only).

    The purge spans every person's connections.

    With `sub_key`, `key` names a group (array-of-objects) property and only
    `sub_key` is removed from each row, leaving the rest of the row and the
    array itself in place.

    Each edge is saved through the unit of work, so `updated_at` (and therefore
    the ETag) changes and a client holding a stale copy gets a 412 on its next
    save instead of writing the purged value back.
    """

    access: ClassVar[Access] = Content(GraphPermission.PURGE_EDGE_TYPE_ATTRIBUTE)

    async def _handle(
        self, command: PurgeEdgeTypeAttributeCommand, actor: Actor
    ) -> None:
        """Purge the key; the count is logged, not returned (it spans every person)."""
        purged = 0
        async with self._uow as repos:
            edge_type = await repos.edge_types.get(
                command.edge_type_id, scope=self.scope(actor)
            )
            if edge_type is None:
                raise EdgeTypeNotFoundError(
                    f"EdgeType {command.edge_type_id} not found"
                )
            slug = str(edge_type.slug)
            after: uuid.UUID | None = None
            run_id = uuid.uuid7()
            while page := await repos.edges.list_with_attribute(
                slug,
                command.key,
                scope=owner_scope(edge_type.owner_id),
                sub_key=command.sub_key,
                after=after,
                limit=_PAGE_SIZE,
            ):
                for edge in page:
                    async with recording_connection(
                        repos, edge, actor, cause=ChangeCause.SYSTEM, run_id=run_id
                    ):
                        edge.update(
                            attributes=purged_attributes(
                                edge.attributes, command.key, command.sub_key
                            )
                        )
                        await repos.edges.save(edge)
                purged += len(page)
                after = page[-1].id
            await record_type(
                repos,
                edge_type,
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
            "edge type attribute purged",
            edge_type_id=command.edge_type_id,
            key=command.key,
            sub_key=command.sub_key,
            purged=purged,
        )
