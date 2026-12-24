import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar

import structlog

from app.modules.graph.application._validate_attributes import validate_attributes
from app.modules.graph.application.choice_lists import resolve_choice_lists
from app.modules.graph.application.extra_schema_limits import check_extra_schema_limits
from app.modules.graph.application.parent_type import resolve_effective_schema
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.record_history import (
    record_type_created,
    recording_item,
)
from app.modules.graph.application.schema_meta import (
    check_schema_definition,
    merge_attribute_schemas,
)
from app.modules.graph.application.type_scope import owner_scope
from app.modules.graph.domain.errors import NodeNotFoundError
from app.modules.graph.domain.history import ChangeCause
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.graph.ports.choice_list_source import ChoiceListSource  # noqa: TC001
from app.modules.graph.ports.unit_of_work import GraphRepos, GraphUnitOfWork
from app.shared_kernel.access import Access, Content

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import StaleVersionError
from app.shared_kernel.slug import slugify

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class UpdateNodeCommand:
    """Request to update a node's editable fields.

    A field left as `None` is unchanged. `type` can be set or changed, and
    `clear_type` removes it (it wins over `type`); the node's attributes are kept
    either way.
    """

    node_id: uuid.UUID
    name: str | None = field(default=None)
    type: str | None = field(default=None)
    clear_type: bool = field(default=False)
    description: str | None = field(default=None)
    attributes: dict[str, Any] | None = field(default=None)
    favourite: bool | None = field(default=None)
    tags: list[str] | None = field(default=None)
    extra_schema: dict[str, Any] | None = field(default=None)
    # The item's `updated_at` as the caller read it: if the item has moved on, the
    # update is refused, checked in the same transaction as the write.
    expected_version: datetime | None = field(default=None)
    # Why, for the history; the API leaves it as the person's own edit.
    cause: ChangeCause = ChangeCause.EDIT
    # Set by an undo: the bulk run it belongs to and the entry it puts back.
    run_id: uuid.UUID | None = None
    undoes: uuid.UUID | None = None
    # The group of changes one applied review made, to be undone together.
    group_id: uuid.UUID | None = None


class UpdateNode(CommandHandler[GraphUnitOfWork, UpdateNodeCommand, Node]):
    """Update an existing node's editable fields."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_WRITE)

    def __init__(
        self,
        uow: GraphUnitOfWork,
        guard: AccessGuard,
        choice_lists: ChoiceListSource | None = None,
    ) -> None:
        super().__init__(uow, guard)
        self._choice_lists = choice_lists

    async def _handle(self, command: UpdateNodeCommand, actor: Actor) -> Node:
        """Apply `command`'s changes to the node and commit."""
        if command.extra_schema is not None:
            check_schema_definition(command.extra_schema)
        async with self._uow as repos:
            node = await repos.nodes.get(command.node_id, scope=self.scope(actor))
            if node is None:
                raise NodeNotFoundError(f"Node {command.node_id} not found")
            self._guard.assert_can_modify(actor, node.owner_id)
            if (
                command.expected_version is not None
                and node.updated_at != command.expected_version
            ):
                raise StaleVersionError("This item has changed since you read it.")

            if command.extra_schema is not None:
                check_extra_schema_limits(
                    command.extra_schema, previous=node.extra_schema
                )

            # The type the item will have once this command is applied: clearing wins
            # over a type in the same command, and it is what the checks below use.
            new_type = None if command.clear_type else command.type
            target_type = self._target_type(node, new_type, command.clear_type)
            if command.attributes is not None or target_type != node.type:
                await self._validate(repos, node, target_type, command)

            # A favourite is the caller's own, so changing only that leaves the item,
            # its timestamp and everyone else's view of it alone.
            if self._edits_item(command):
                async with recording_item(
                    repos,
                    node,
                    actor,
                    cause=command.cause,
                    run_id=command.run_id,
                    undoes=command.undoes,
                    group_id=command.group_id,
                ):
                    await self._apply_edits(repos, node, command, new_type, actor)
            if command.favourite is not None:
                await repos.nodes.set_favourite(
                    node.id, command.favourite, scope=self.scope(actor)
                )
                node.favourite = command.favourite
            await self._uow.commit()
        logger.info("node updated", node_id=command.node_id)
        return node

    @staticmethod
    async def _apply_edits(
        repos: GraphRepos,
        node: Node,
        command: UpdateNodeCommand,
        new_type: str | None,
        actor: Actor,
    ) -> None:
        """Apply the item's own changes, creating a newly named type, and save."""
        if command.clear_type:
            node.clear_type()
        node.update(
            name=command.name,
            type=new_type,
            description=command.description,
            attributes=command.attributes,
            tags=command.tags,
            extra_schema=command.extra_schema,
        )
        if node.type is not None and new_type is not None:
            slug = node.type
            existing = await repos.node_types.get_by_slug(
                slug, scope=owner_scope(node.owner_id), guard_item_write=True
            )
            if existing is None:
                made = NodeType.create(
                    owner_id=node.owner_id or actor.id, slug=slug, label=new_type
                )
                await repos.node_types.add(made)
                await record_type_created(repos, made, actor, cause=command.cause)
        await repos.nodes.save(node)

    @staticmethod
    def _edits_item(command: UpdateNodeCommand) -> bool:
        """Whether the command changes the item itself, not just the caller's star."""
        return command.clear_type or any(
            value is not None
            for value in (
                command.name,
                command.type,
                command.description,
                command.attributes,
                command.tags,
                command.extra_schema,
            )
        )

    @staticmethod
    def _target_type(node: Node, new_type: str | None, clearing: bool) -> str | None:
        """The slug the node will have after the command, without changing the node.

        A blank or unusable type is left for the domain to refuse when it is applied.
        """
        if clearing:
            return None
        if new_type is None:
            return node.type
        return slugify(new_type) or None

    async def _validate(
        self,
        repos: GraphRepos,
        node: Node,
        type_slug: str | None,
        command: UpdateNodeCommand,
    ) -> None:
        """Check the item's fields against the type it will have.

        Merging the type's schema with the item's own fields refuses a name both
        define, which a type change could otherwise introduce. Values are only
        validated when the command sends them: changing the type keeps the
        existing ones, whether or not the new type has a field for them.
        """
        type_schema: dict[str, Any] | None = None
        if type_slug is not None:
            node_type = await repos.node_types.get_by_slug(
                type_slug, scope=owner_scope(node.owner_id)
            )
            type_schema = (
                await resolve_effective_schema(
                    repos, node_type, scope=owner_scope(node.owner_id)
                )
                if node_type
                else None
            )
        extra_schema = (
            command.extra_schema
            if command.extra_schema is not None
            else node.extra_schema
        )
        merged = merge_attribute_schemas(type_schema, extra_schema)
        if command.attributes is None:
            return
        schema = await resolve_choice_lists(merged, self._choice_lists)
        if schema is not None:
            validate_attributes(schema, command.attributes, previous=node.attributes)
