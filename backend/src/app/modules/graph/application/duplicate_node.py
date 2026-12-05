import copy
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.graph.application._check_item_types import load_type_parents
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.record_history import (
    record_connected,
    record_created,
)
from app.modules.graph.application.retype_copy import (
    fields_it_has_now,
    fields_of_type,
    own_fields_beside,
    split_values,
    target_type,
)
from app.modules.graph.application.type_scope import owner_scope
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.errors import NodeNotFoundError
from app.modules.graph.domain.node import Node

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.graph.ports.choice_list_source import ChoiceListSource  # noqa: TC001
from app.modules.graph.ports.item_companions import ItemCompanions  # noqa: TC001
from app.modules.graph.ports.unit_of_work import GraphRepos, GraphUnitOfWork
from app.shared_kernel.access import Access, Content

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()

_EDGE_PAGE = 200


def _swap(end: uuid.UUID, source_id: uuid.UUID, node_id: uuid.UUID) -> uuid.UUID:
    """Return the copy's id where a connection end is the original, else the end."""
    return node_id if end == source_id else end


@dataclass(kw_only=True)
class DuplicateNodeCommand:
    """Request to copy an item under a new name.

    The fields and tags are always copied. Each flag adds one more thing from the
    original: its connections, its media (every attachment but the cover), its
    cover, and its manual collections.

    `type` makes the copy as another type and `clear_type` with none (it wins). It
    then takes only the values that type has a field for, unless `keep_unmatched`.
    """

    node_id: uuid.UUID
    name: str
    copy_relationships: bool = field(default=False)
    copy_media: bool = field(default=False)
    copy_cover: bool = field(default=False)
    copy_collections: bool = field(default=False)
    type: str | None = field(default=None)
    clear_type: bool = field(default=False)
    keep_unmatched: bool = field(default=False)


class DuplicateNode(CommandHandler[GraphUnitOfWork, DuplicateNodeCommand, Node]):
    """Create a new item from an existing one, owned by the caller.

    The copy has its own id and timestamps and is not a favourite. Media and
    collection membership live in other modules, so they are copied after the
    item commits: a failure there leaves the copy without them rather than
    undoing it.
    """

    access: ClassVar[Access] = Content(GraphPermission.ITEM_WRITE)

    def __init__(
        self,
        uow: GraphUnitOfWork,
        guard: AccessGuard,
        companions: ItemCompanions,
        choice_lists: ChoiceListSource | None = None,
    ) -> None:
        super().__init__(uow, guard)
        self._companions = companions
        self._choice_lists = choice_lists

    async def _handle(self, command: DuplicateNodeCommand, actor: Actor) -> Node:
        """Copy the item and whatever else `command` asks for."""
        async with self._uow as repos:
            source = await repos.nodes.get(command.node_id, scope=self.scope(actor))
            if source is None:
                raise NodeNotFoundError(f"Node {command.node_id} not found")
            self._guard.assert_can_view(actor, source.owner_id)
            slug = target_type(source, command.type, clear=command.clear_type)
            changed = slug != source.type
            attributes = copy.deepcopy(source.attributes)
            extra_schema = copy.deepcopy(source.extra_schema)
            if changed:
                new_schema = await fields_of_type(
                    repos, slug, scope=self.scope(actor), guard_item_write=True
                )
                if command.keep_unmatched:
                    extra_schema = own_fields_beside(source.extra_schema, new_schema)
                else:
                    attributes, _ = await split_values(
                        source,
                        await fields_it_has_now(repos, source),
                        new_schema,
                        choice_lists=self._choice_lists,
                    )
                    extra_schema = None
            node = Node.create(
                owner_id=actor.id,
                name=command.name,
                type=slug,
                description=source.description,
                attributes=attributes,
                tags=list(source.tags),
                extra_schema=extra_schema,
            )
            await repos.nodes.add(node)
            await record_created(repos, node, actor)
            if command.copy_relationships:
                await self._copy_edges(repos, source.id, node, actor, changed=changed)
            await self._uow.commit()
        if command.copy_media or command.copy_cover:
            await self._companions.copy_media(
                source.id,
                node.id,
                attachments=command.copy_media,
                cover=command.copy_cover,
                actor=actor,
            )
        if command.copy_collections:
            await self._companions.copy_collections(source.id, node.id, actor=actor)
        logger.info("node duplicated", node_id=node.id, source_id=source.id)
        return node

    async def _copy_edges(
        self,
        repos: GraphRepos,
        source_id: uuid.UUID,
        node: Node,
        actor: Actor,
        *,
        changed: bool,
    ) -> None:
        """Repeat each of the source's connections on the copy, same direction.

        A copy made as another type leaves out those its type cannot have.
        """
        edges = repos.edges
        scope = self.scope(actor)
        after: uuid.UUID | None = None
        while page := await edges.list_for_node(
            source_id, scope=scope, after=after, limit=_EDGE_PAGE
        ):
            for edge in page:
                self._guard.assert_can_view(actor, edge.owner_id)
                if changed and not await self._can_have(repos, edge, source_id, node):
                    continue
                made = Edge.create(
                    owner_id=actor.id,
                    source_id=_swap(edge.source_id, source_id, node.id),
                    target_id=_swap(edge.target_id, source_id, node.id),
                    type=edge.type,
                    attributes=copy.deepcopy(edge.attributes),
                )
                await edges.add(made)
                await record_connected(repos, made, actor)
            after = page[-1].id

    async def _can_have(
        self, repos: GraphRepos, edge: Edge, source_id: uuid.UUID, node: Node
    ) -> bool:
        """Whether the connection type's limits allow the copy where the item was."""
        scope = owner_scope(edge.owner_id)
        edge_type = await repos.edge_types.get_by_slug(edge.type, scope=scope)
        if edge_type is None:
            return True
        parents = await load_type_parents(repos, edge_type, scope)
        allowed_at = (
            (edge.source_id, edge_type.source_types),
            (edge.target_id, edge_type.target_types),
        )
        return all(
            end != source_id
            or not allowed
            or node.type in allowed
            or parents.get(node.type or "") in allowed
            for end, allowed in allowed_at
        )
