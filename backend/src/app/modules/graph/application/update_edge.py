import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

import structlog

from app.modules.graph.application._validate_attributes import validate_attributes
from app.modules.graph.application.choice_lists import resolve_choice_lists
from app.modules.graph.application.edge_type_parent import as_applied
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.record_history import recording_connection
from app.modules.graph.application.type_scope import owner_scope
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.errors import EdgeNotFoundError
from app.modules.graph.domain.history import ChangeCause

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.graph.ports.choice_list_source import ChoiceListSource  # noqa: TC001
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.slug import slugify

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class UpdateEdgeCommand:
    """Request to update an edge's editable fields.

    `attributes` left as `None` is unchanged - `source_id`/`target_id`/`type`
    aren't editable.
    """

    edge_id: uuid.UUID
    attributes: dict[str, Any] | None = field(default=None)
    # Set by an undo: why, which run and which entry it puts back.
    cause: ChangeCause = ChangeCause.EDIT
    run_id: uuid.UUID | None = None
    undoes: uuid.UUID | None = None


class UpdateEdge(CommandHandler[GraphUnitOfWork, UpdateEdgeCommand, Edge]):
    """Update an existing edge's editable fields."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_WRITE)

    def __init__(
        self,
        uow: GraphUnitOfWork,
        guard: AccessGuard,
        choice_lists: ChoiceListSource | None = None,
    ) -> None:
        super().__init__(uow, guard)
        self._choice_lists = choice_lists

    async def _handle(self, command: UpdateEdgeCommand, actor: Actor) -> Edge:
        """Apply `command`'s changes to the edge and commit."""
        async with self._uow as repos:
            edge = await repos.edges.get(command.edge_id, scope=self.scope(actor))
            if edge is None:
                raise EdgeNotFoundError(f"Edge {command.edge_id} not found")
            self._guard.assert_can_modify(actor, edge.owner_id)

            if command.attributes is not None:
                edge_type = await repos.edge_types.get_by_slug(
                    slugify(edge.type), scope=owner_scope(edge.owner_id)
                )
                if edge_type is not None:
                    edge_type = await as_applied(
                        repos, edge_type, scope=owner_scope(edge.owner_id)
                    )
                if edge_type is not None and edge_type.attributes_schema is not None:
                    schema = await resolve_choice_lists(
                        edge_type.attributes_schema, self._choice_lists
                    )
                    validate_attributes(
                        schema,
                        command.attributes,
                        previous=edge.attributes,
                    )

            async with recording_connection(
                repos,
                edge,
                actor,
                cause=command.cause,
                run_id=command.run_id,
                undoes=command.undoes,
            ):
                edge.update(attributes=command.attributes)
                await repos.edges.save(edge)
            await self._uow.commit()
        logger.info("edge updated", edge_id=command.edge_id)
        return edge
