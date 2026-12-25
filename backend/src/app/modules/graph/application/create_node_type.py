import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

import jsonschema
import structlog

from app.modules.graph.application.choice_lists import check_list_refs, strip_list_enums
from app.modules.graph.application.parent_type import (
    check_can_be_subtype,
    parent_properties,
    with_inherited,
)
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.record_history import record_type_created
from app.modules.graph.application.schema_meta import check_meta_shape
from app.modules.graph.domain.errors import (
    InvalidSchemaError,
    NodeTypeSlugConflictError,
)
from app.modules.graph.domain.history import ChangeCause
from app.modules.graph.domain.node_type import NodeType
from app.modules.graph.domain.type_settings import TypeSettings

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.graph.ports.choice_list_source import ChoiceListSource  # noqa: TC001
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class CreateNodeTypeCommand:
    """Request to create a new node type."""

    slug: str
    label: str
    description: str | None = field(default=None)
    attributes_schema: dict[str, Any] | None = field(default=None)
    icon: str | None = field(default=None)
    colour: str | None = field(default=None)
    parent: str | None = field(default=None)
    settings: TypeSettings | None = field(default=None)
    cause: ChangeCause = field(default=ChangeCause.EDIT)
    run_id: uuid.UUID | None = None


class CreateNodeType(CommandHandler[GraphUnitOfWork, CreateNodeTypeCommand, NodeType]):
    """Create and persist a new node type."""

    access: ClassVar[Access] = Content(GraphPermission.TYPE_WRITE)

    def __init__(
        self,
        uow: GraphUnitOfWork,
        guard: AccessGuard,
        choice_lists: ChoiceListSource | None = None,
    ) -> None:
        super().__init__(uow, guard)
        self._choice_lists = choice_lists

    async def _handle(self, command: CreateNodeTypeCommand, actor: Actor) -> NodeType:
        """Create a node type from `command` and commit it."""
        if command.attributes_schema is not None:
            try:
                jsonschema.validators.validator_for(
                    command.attributes_schema
                ).check_schema(command.attributes_schema)
            except jsonschema.SchemaError as exc:
                raise InvalidSchemaError(str(exc.message)) from exc
            attributes_schema = strip_list_enums(command.attributes_schema)
            await check_list_refs(attributes_schema, self._choice_lists)
        else:
            attributes_schema = None
        async with self._uow as repos:
            if (
                await repos.node_types.get_by_slug(
                    command.slug, scope=self.scope(actor)
                )
                is not None
            ):
                raise NodeTypeSlugConflictError(
                    f"NodeType with slug '{command.slug}' already exists"
                )
            node_type = NodeType.create(
                owner_id=actor.id,
                slug=command.slug,
                label=command.label,
                description=command.description,
                attributes_schema=attributes_schema,
                icon=command.icon,
                colour=command.colour,
                parent=command.parent,
                settings=command.settings,
            )
            inherited = None
            if node_type.parent is not None:
                parent_type = await check_can_be_subtype(
                    repos,
                    slug=str(node_type.slug),
                    schema=attributes_schema,
                    parent=node_type.parent,
                    scope=self.scope(actor),
                )
                inherited = parent_properties(parent_type)
            # A subtype may highlight a field it inherits, so this needs the parent.
            if attributes_schema is not None:
                check_meta_shape(attributes_schema, inherited=inherited)
            await repos.node_types.add(node_type)
            await record_type_created(
                repos,
                node_type,
                actor,
                cause=command.cause,
                run_id=command.run_id,
            )
            await self._uow.commit()
            created = await with_inherited(repos, node_type, scope=self.scope(actor))
        logger.info("node type created", node_type_id=node_type.id, slug=command.slug)
        return created
