import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

import jsonschema
import structlog

from app.modules.graph.application.choice_lists import check_list_refs, strip_list_enums
from app.modules.graph.application.edge_type_parent import (
    check_edge_type_parent,
    with_effective,
)
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.record_history import record_type_created
from app.modules.graph.application.schema_meta import check_meta_shape
from app.modules.graph.domain.edge_type import EdgeType, Holder
from app.modules.graph.domain.errors import (
    EdgeTypeSlugConflictError,
    InvalidSchemaError,
)
from app.modules.graph.domain.history import ChangeCause

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.graph.ports.choice_list_source import ChoiceListSource  # noqa: TC001
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.slug import slugify

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class CreateEdgeTypeCommand:
    """Request to create a new edge type."""

    slug: str
    label: str
    reverse_label: str | None = field(default=None)
    description: str | None = field(default=None)
    directional: bool = field(default=True)
    holder: Holder = field(default="none")
    source_types: tuple[str, ...] = field(default=())
    target_types: tuple[str, ...] = field(default=())
    attributes_schema: dict[str, Any] | None = field(default=None)
    parent: str | None = field(default=None)
    cause: ChangeCause = field(default=ChangeCause.EDIT)
    run_id: uuid.UUID | None = None


class CreateEdgeType(CommandHandler[GraphUnitOfWork, CreateEdgeTypeCommand, EdgeType]):
    """Create and persist a new edge type."""

    access: ClassVar[Access] = Content(GraphPermission.TYPE_WRITE)

    def __init__(
        self,
        uow: GraphUnitOfWork,
        guard: AccessGuard,
        choice_lists: ChoiceListSource | None = None,
    ) -> None:
        super().__init__(uow, guard)
        self._choice_lists = choice_lists

    async def _handle(self, command: CreateEdgeTypeCommand, actor: Actor) -> EdgeType:
        """Create an edge type from `command` and commit it."""
        if command.attributes_schema is not None:
            try:
                jsonschema.validators.validator_for(
                    command.attributes_schema
                ).check_schema(command.attributes_schema)
            except jsonschema.SchemaError as exc:
                raise InvalidSchemaError(str(exc.message)) from exc
            check_meta_shape(command.attributes_schema)
            attributes_schema = strip_list_enums(command.attributes_schema)
            await check_list_refs(attributes_schema, self._choice_lists)
        else:
            attributes_schema = None
        async with self._uow as repos:
            slug = slugify(command.slug)
            if (
                await repos.edge_types.get_by_slug(slug, scope=self.scope(actor))
                is not None
            ):
                raise EdgeTypeSlugConflictError(
                    f"Edge type with slug '{slug}' already exists"
                )
            parent = None if command.parent is None else slugify(command.parent)
            if parent is not None:
                await check_edge_type_parent(
                    repos,
                    slug=slug,
                    schema=attributes_schema,
                    parent=parent,
                    scope=self.scope(actor),
                )
            edge_type = EdgeType.create(
                owner_id=actor.id,
                slug=slug,
                label=command.label,
                reverse_label=command.reverse_label,
                description=command.description,
                directional=command.directional,
                holder=command.holder,
                source_types=command.source_types,
                target_types=command.target_types,
                attributes_schema=attributes_schema,
                parent=parent,
            )
            await repos.edge_types.add(edge_type)
            await record_type_created(
                repos,
                edge_type,
                actor,
                cause=command.cause,
                run_id=command.run_id,
            )
            shown = await with_effective(repos, edge_type, scope=self.scope(actor))
            await self._uow.commit()
        logger.info(
            "edge type created", edge_type_id=edge_type.id, slug=str(edge_type.slug)
        )
        return shown
