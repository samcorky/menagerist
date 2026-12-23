import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

import jsonschema
import structlog

from app.modules.graph.application.choice_lists import check_list_refs, strip_list_enums
from app.modules.graph.application.edge_type_parent import (
    check_edge_type_parent,
    check_subtypes_keep_their_fields,
    with_effective,
)
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.record_history import recording_type
from app.modules.graph.application.schema_meta import check_meta_shape
from app.modules.graph.domain.edge_type import EdgeType, Holder
from app.modules.graph.domain.errors import (
    EdgeTypeNotFoundError,
    EdgeTypeSlugConflictError,
    InvalidSchemaError,
)
from app.modules.graph.domain.history import ChangeCause
from app.modules.graph.domain.query import rename_connection_search, rename_relationship

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.graph.ports.choice_list_source import ChoiceListSource  # noqa: TC001
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.slug import slugify

if TYPE_CHECKING:
    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class UpdateEdgeTypeCommand:
    """Request to update an existing edge type."""

    edge_type_id: uuid.UUID
    label: str | None = field(default=None)
    reverse_label: str | None = field(default=None)
    description: str | None = field(default=None)
    directional: bool | None = field(default=None)
    holder: Holder | None = field(default=None)
    source_types: tuple[str, ...] | None = field(default=None)
    target_types: tuple[str, ...] | None = field(default=None)
    attributes_schema: dict[str, Any] | None = field(default=None)
    parent: str | None = field(default=None)
    clear_parent: bool = field(default=False)
    slug: str | None = field(default=None)
    # Set by an undo: why, and which entry it puts back.
    cause: ChangeCause = field(default=ChangeCause.EDIT)
    undoes: uuid.UUID | None = field(default=None)


class UpdateEdgeType(CommandHandler[GraphUnitOfWork, UpdateEdgeTypeCommand, EdgeType]):
    """Apply partial updates to an existing edge type."""

    access: ClassVar[Access] = Content(GraphPermission.TYPE_WRITE)

    def __init__(
        self,
        uow: GraphUnitOfWork,
        guard: AccessGuard,
        choice_lists: ChoiceListSource | None = None,
    ) -> None:
        super().__init__(uow, guard)
        self._choice_lists = choice_lists

    async def _handle(self, command: UpdateEdgeTypeCommand, actor: Actor) -> EdgeType:
        """Apply the update and commit."""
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
            edge_type = await repos.edge_types.get(
                command.edge_type_id, scope=self.scope(actor)
            )
            if edge_type is None:
                raise EdgeTypeNotFoundError(
                    f"Edge type {command.edge_type_id} not found"
                )
            async with recording_type(
                repos, edge_type, actor, cause=command.cause, undoes=command.undoes
            ):
                if command.slug is not None:
                    await self._rename(repos, edge_type, command.slug)
                parent = None if command.parent is None else slugify(command.parent)
                await _check_family(
                    repos,
                    edge_type,
                    parent=None if command.clear_parent else parent or edge_type.parent,
                    new_schema=attributes_schema,
                    moved=parent is not None,
                    scope=self.scope(actor),
                )
                edge_type.update(
                    label=command.label,
                    reverse_label=command.reverse_label,
                    description=command.description,
                    directional=command.directional,
                    holder=command.holder,
                    source_types=command.source_types,
                    target_types=command.target_types,
                    attributes_schema=attributes_schema,
                    parent=parent,
                    clear_parent=command.clear_parent,
                )
                await repos.edge_types.save(edge_type)
            shown = await with_effective(repos, edge_type, scope=self.scope(actor))
            await self._uow.commit()
        logger.info("edge type updated", edge_type_id=command.edge_type_id)
        return shown

    async def _rename(self, repos: GraphRepos, edge_type: EdgeType, slug: str) -> None:
        """Change the slug, and everything of the owner's that names the type by it."""
        old, new = str(edge_type.slug), slugify(slug)
        if new == old:
            return
        # The owner's own: another person's type may share the old slug.
        owners = (
            ContentFilter.everyone()
            if edge_type.owner_id is None
            else ContentFilter.of(edge_type.owner_id)
        )
        if new and (
            await repos.edge_types.get_by_slug(new, scope=owners) is not None
            or await repos.edges.has_edges_of_type(new, scope=owners)
        ):
            raise EdgeTypeSlugConflictError(f"The slug '{new}' is already in use")
        edge_type.rename_slug(slug)
        # Saved first, so the rows below never name a slug no type holds.
        await repos.edge_types.save(edge_type)
        moved = await repos.edges.retype(old, new, scope=owners)
        await repos.edge_types.reparent(old, new, scope=owners)
        if repos.stored_queries is not None:
            await repos.stored_queries.rewrite(
                lambda stored: rename_relationship(stored, old, new),
                scope=owners,
                connection_change=lambda stored: rename_connection_search(
                    stored, old, new
                ),
            )
        logger.info("edge type slug renamed", old=old, new=new, connections=moved)


async def _check_family(
    repos: GraphRepos,
    edge_type: EdgeType,
    *,
    parent: str | None,
    new_schema: dict[str, Any] | None,
    moved: bool,
    scope: ContentFilter,
) -> None:
    """Check the parent the type will have, and its fields against its family's."""
    schema = new_schema if new_schema is not None else edge_type.attributes_schema
    if parent is not None and (moved or new_schema is not None):
        await check_edge_type_parent(
            repos, slug=str(edge_type.slug), schema=schema, parent=parent, scope=scope
        )
    if new_schema is not None:
        await check_subtypes_keep_their_fields(
            repos, parent=edge_type, schema=new_schema, scope=scope
        )
