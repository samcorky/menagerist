"""Deleting a type records the items that lose it; the deletion can be undone."""

import uuid

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)
from app.modules.graph.application.create_edge_type import (
    CreateEdgeType,
    CreateEdgeTypeCommand,
)
from app.modules.graph.application.create_node import CreateNode, CreateNodeCommand
from app.modules.graph.application.create_node_type import (
    CreateNodeType,
    CreateNodeTypeCommand,
)
from app.modules.graph.application.delete_edge import DeleteEdge
from app.modules.graph.application.delete_edge_type import (
    DeleteEdgeType,
    DeleteEdgeTypeCommand,
)
from app.modules.graph.application.delete_node_type import (
    DeleteNodeType,
    DeleteNodeTypeCommand,
)
from app.modules.graph.application.restore_edge import RestoreEdge
from app.modules.graph.application.restore_edge_type import (
    RestoreEdgeType,
    RestoreEdgeTypeCommand,
)
from app.modules.graph.application.restore_node import RestoreNode
from app.modules.graph.application.restore_node_type import (
    RestoreNodeType,
    RestoreNodeTypeCommand,
)
from app.modules.graph.application.undo_entry import EntryUndoer
from app.modules.graph.application.undo_run import UndoRun
from app.modules.graph.application.undo_type_deletion import (
    UndoTypeDeletion,
    UndoTypeDeletionCommand,
)
from app.modules.graph.application.update_edge import UpdateEdge
from app.modules.graph.application.update_node import UpdateNode
from app.modules.graph.domain.errors import (
    EdgeTypeDeletedError,
    EdgeTypeNotFoundError,
    EdgeTypeSlugConflictError,
    NodeTypeDeletedError,
    NodeTypeNotFoundError,
    NodeTypeSlugConflictError,
)
from app.modules.graph.domain.history import ChangeCause, HistoryKind, SubjectKind
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter

PERSON = Actor(id=uuid.UUID(int=7), roles=frozenset({"admin"}))
GUARD = InMemoryAccessGuard()
EVERYONE = ContentFilter.everyone()


class World:
    """One in-memory graph and every use case a type's deletion touches."""

    def __init__(self) -> None:
        self.repos = build_in_memory_graph_repos()
        self.uow = create_in_memory_graph_uow(self.repos)
        self.restore_node_type = RestoreNodeType(self.uow, GUARD)
        self.restore_edge_type = RestoreEdgeType(self.uow, GUARD)
        undoer = EntryUndoer(
            self.uow,
            GUARD,
            update_node=UpdateNode(self.uow, GUARD),
            update_edge=UpdateEdge(self.uow, GUARD),
            delete_edge=DeleteEdge(self.uow, GUARD),
            restore_node=RestoreNode(self.uow, GUARD),
            restore_edge=RestoreEdge(self.uow, GUARD),
            restore_node_type=self.restore_node_type,
            restore_edge_type=self.restore_edge_type,
        )
        self.undo = UndoTypeDeletion(self.uow, GUARD, UndoRun(self.uow, GUARD, undoer))

    async def node_type(
        self, slug: str = "film", parent: str | None = None
    ) -> uuid.UUID:
        """Create an item type."""
        made = await CreateNodeType(self.uow, GUARD).handle(
            CreateNodeTypeCommand(slug=slug, label=slug.title(), parent=parent), PERSON
        )
        return made.id

    async def item(self, name: str, type_slug: str | None) -> uuid.UUID:
        """Create an item of a type."""
        made = await CreateNode(self.uow, GUARD).handle(
            CreateNodeCommand(name=name, type=type_slug), PERSON
        )
        return made.id

    async def delete(self, type_id: uuid.UUID) -> None:
        """Delete an item type."""
        await DeleteNodeType(self.uow, GUARD).handle(
            DeleteNodeTypeCommand(node_type_id=type_id), PERSON
        )

    async def edge_type(self) -> uuid.UUID:
        """Create and delete a connection type."""
        made = await CreateEdgeType(self.uow, GUARD).handle(
            CreateEdgeTypeCommand(slug="owns", label="Owns"), PERSON
        )
        await DeleteEdgeType(self.uow, GUARD).handle(
            DeleteEdgeTypeCommand(edge_type_id=made.id), PERSON
        )
        return made.id

    async def type_of(self, item_id: uuid.UUID) -> str | None:
        """The item's type slug."""
        node = await self.repos.nodes.get(item_id, scope=EVERYONE)
        assert node is not None
        return node.type


async def test_deleting_a_type_records_each_item_that_loses_it() -> None:
    """Each item gets an entry under one run, shared with the type's deletion."""
    world = World()
    type_id = await world.node_type()
    item = await world.item("A", "film")
    await world.delete(type_id)

    assert world.repos.history is not None
    entries = await world.repos.history.list_for_item(item, scope=EVERYONE)
    cleared = entries[0]
    assert cleared.run_id is not None
    assert cleared.kind is HistoryKind.ITEM_UPDATED
    assert cleared.cause is ChangeCause.BULK
    assert cleared.changes["type"] == {"old": "film"}
    deleted = next(
        e
        for e in (
            await world.repos.history.list_for_run(cleared.run_id, scope=EVERYONE)
        )
        if e.kind is HistoryKind.TYPE_DELETED
    )
    assert deleted.subject_id == type_id


async def test_undoing_a_deletion_brings_back_the_type_and_its_items() -> None:
    """The type first, then each item takes it again."""
    world = World()
    type_id = await world.node_type()
    item = await world.item("A", "film")
    await world.delete(type_id)
    assert await world.type_of(item) is None

    outcome = await world.undo.handle(
        UndoTypeDeletionCommand(subject_kind=SubjectKind.NODE_TYPE, type_id=type_id),
        PERSON,
    )

    assert len(outcome.items) == 2, outcome
    assert any(e.reversed for e in outcome.items), outcome
    assert any(e.restored == ("type",) for e in outcome.items), outcome
    assert await world.type_of(item) == "film"
    restored = await world.repos.node_types.get(type_id, scope=EVERYONE)
    assert restored is not None
    assert not restored.is_deleted


async def test_a_connection_type_comes_back_with_its_deletion_undone() -> None:
    """A connection type has no items to put back."""
    world = World()
    type_id = await world.edge_type()

    await world.undo.handle(
        UndoTypeDeletionCommand(subject_kind=SubjectKind.EDGE_TYPE, type_id=type_id),
        PERSON,
    )

    assert await world.repos.edge_types.get(type_id, scope=EVERYONE) is not None


async def test_a_type_that_is_not_deleted_has_no_deletion_to_undo() -> None:
    """Only a deleted type can be brought back."""
    world = World()
    live = await world.node_type()
    live_edge = (
        await CreateEdgeType(world.uow, GUARD).handle(
            CreateEdgeTypeCommand(slug="owns", label="Owns"), PERSON
        )
    ).id

    with pytest.raises(NodeTypeNotFoundError):
        await world.undo.handle(
            UndoTypeDeletionCommand(subject_kind=SubjectKind.NODE_TYPE, type_id=live),
            PERSON,
        )
    with pytest.raises(EdgeTypeNotFoundError):
        await world.undo.handle(
            UndoTypeDeletionCommand(
                subject_kind=SubjectKind.EDGE_TYPE, type_id=live_edge
            ),
            PERSON,
        )


async def test_a_deleted_type_without_a_recorded_deletion_cannot_be_undone() -> None:
    """History may be missing; the undo then says it was not found."""
    world = World()
    type_id = await world.node_type()
    node_type = await world.repos.node_types.get(type_id, scope=EVERYONE)
    assert node_type is not None
    node_type.soft_delete()
    await world.repos.node_types.save(node_type)

    with pytest.raises(NodeTypeNotFoundError):
        await world.undo.handle(
            UndoTypeDeletionCommand(
                subject_kind=SubjectKind.NODE_TYPE, type_id=type_id
            ),
            PERSON,
        )


async def test_a_type_whose_slug_was_taken_is_not_restored() -> None:
    """Another live type has the slug, so restoring would make two."""
    world = World()
    type_id = await world.node_type()
    await world.delete(type_id)
    await world.node_type()

    with pytest.raises(NodeTypeSlugConflictError):
        await world.restore_node_type.handle(
            RestoreNodeTypeCommand(node_type_id=type_id), PERSON
        )


async def test_a_subtype_whose_parent_is_gone_is_not_restored() -> None:
    """The parent must be live."""
    world = World()
    parent = await world.node_type()
    child = await world.node_type("short", parent="film")
    await world.delete(child)
    await world.delete(parent)

    with pytest.raises(NodeTypeDeletedError):
        await world.restore_node_type.handle(
            RestoreNodeTypeCommand(node_type_id=child), PERSON
        )


async def test_an_edge_type_whose_slug_or_parent_changed_is_not_restored() -> None:
    """The same two refusals as for an item type."""
    world = World()
    type_id = await world.edge_type()
    await CreateEdgeType(world.uow, GUARD).handle(
        CreateEdgeTypeCommand(slug="owns", label="Owns"), PERSON
    )
    with pytest.raises(EdgeTypeSlugConflictError):
        await world.restore_edge_type.handle(
            RestoreEdgeTypeCommand(edge_type_id=type_id), PERSON
        )

    parent = (
        await CreateEdgeType(world.uow, GUARD).handle(
            CreateEdgeTypeCommand(slug="knows", label="Knows"), PERSON
        )
    ).id
    child = (
        await CreateEdgeType(world.uow, GUARD).handle(
            CreateEdgeTypeCommand(slug="friends", label="Friends", parent="knows"),
            PERSON,
        )
    ).id
    for gone in (child, parent):
        await DeleteEdgeType(world.uow, GUARD).handle(
            DeleteEdgeTypeCommand(edge_type_id=gone), PERSON
        )
    with pytest.raises(EdgeTypeDeletedError):
        await world.restore_edge_type.handle(
            RestoreEdgeTypeCommand(edge_type_id=child), PERSON
        )
    with pytest.raises(EdgeTypeNotFoundError):
        await world.restore_edge_type.handle(
            RestoreEdgeTypeCommand(edge_type_id=uuid.uuid7()), PERSON
        )
    with pytest.raises(NodeTypeNotFoundError):
        await world.restore_node_type.handle(
            RestoreNodeTypeCommand(node_type_id=uuid.uuid7()), PERSON
        )
