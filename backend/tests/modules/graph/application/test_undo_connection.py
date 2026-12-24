"""Undoing changes to a connection, or its addition or removal (#1328)."""

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)
from app.modules.graph.application.create_edge import CreateEdge, CreateEdgeCommand
from app.modules.graph.application.create_edges import CreateEdges, CreateEdgesCommand
from app.modules.graph.application.create_node import CreateNode, CreateNodeCommand
from app.modules.graph.application.delete_edge import DeleteEdge, DeleteEdgeCommand
from app.modules.graph.application.restore_edge import RestoreEdge
from app.modules.graph.application.restore_edge_type import RestoreEdgeType
from app.modules.graph.application.restore_node import RestoreNode
from app.modules.graph.application.restore_node_type import RestoreNodeType
from app.modules.graph.application.undo_entry import EntryUndoer
from app.modules.graph.application.undo_item_change import (
    UndoItemChange,
    UndoItemChangeCommand,
)
from app.modules.graph.application.undo_run import UndoRun, UndoRunCommand
from app.modules.graph.application.update_edge import UpdateEdge, UpdateEdgeCommand
from app.modules.graph.application.update_node import UpdateNode
from app.modules.graph.domain.errors import ConnectionEndMissingError, NotUndoableError
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
)
from app.modules.graph.domain.undo import FileUndone, SkipReason
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ConflictError

if TYPE_CHECKING:
    from app.modules.graph.domain.edge import Edge
    from app.modules.graph.domain.node import Node

PERSON = Actor(id=uuid.UUID(int=7), roles=frozenset({"admin"}))
GUARD = InMemoryAccessGuard()


class World:
    """Two items, a connection between them, and the use cases that undo it."""

    def __init__(self) -> None:
        self.repos = build_in_memory_graph_repos()
        self.uow = create_in_memory_graph_uow(self.repos)
        undoer = EntryUndoer(
            self.uow,
            GUARD,
            update_node=UpdateNode(self.uow, GUARD),
            update_edge=UpdateEdge(self.uow, GUARD),
            delete_edge=DeleteEdge(self.uow, GUARD),
            restore_node=RestoreNode(self.uow, GUARD),
            restore_edge=RestoreEdge(self.uow, GUARD),
            restore_node_type=RestoreNodeType(self.uow, GUARD),
            restore_edge_type=RestoreEdgeType(self.uow, GUARD),
        )
        self.undo = UndoItemChange(self.uow, GUARD, undoer)
        self.undo_run = UndoRun(self.uow, GUARD, undoer)

    async def item(self, name: str) -> Node:
        """Create an item."""
        return await CreateNode(self.uow, GUARD).handle(
            CreateNodeCommand(name=name), PERSON
        )

    async def connect(self, source: Node, target: Node, **attributes: object) -> Edge:
        """Connect two items."""
        return await CreateEdge(self.uow, GUARD).handle(
            CreateEdgeCommand(
                source_id=source.id,
                target_id=target.id,
                type="owns",
                attributes=dict(attributes),
            ),
            PERSON,
        )

    async def newest(self, item: Node) -> HistoryEntry:
        """The newest connection entry on the item."""
        assert self.repos.history is not None
        found = await self.repos.history.list_for_item(
            item.id, scope=ContentFilter.everyone()
        )
        return next(e for e in found if e.subject_kind is SubjectKind.CONNECTION)

    async def edge(self, edge: Edge) -> Edge | None:
        """The connection as stored, or `None` while it is removed."""
        return await self.repos.edges.get(edge.id, scope=ContentFilter.everyone())


async def test_a_connections_details_can_be_put_back() -> None:
    """Per field, as for an item, recorded on the connection."""
    world = World()
    a, b = await world.item("A"), await world.item("B")
    edge = await world.connect(a, b, since=1999)
    await UpdateEdge(world.uow, GUARD).handle(
        UpdateEdgeCommand(edge_id=edge.id, attributes={"since": 2005}), PERSON
    )
    entry = await world.newest(a)

    outcome = await world.undo.handle(
        UndoItemChangeCommand(item_id=a.id, entry_id=entry.id), PERSON
    )

    assert outcome.restored == ("attributes.since",)
    stored = await world.edge(edge)
    assert stored is not None
    assert stored.attributes == {"since": 1999}
    newest = await world.newest(b)
    assert (newest.cause, newest.undoes) == (ChangeCause.UNDO, entry.id)


async def test_a_connection_detail_changed_since_is_left() -> None:
    """The same rule as for an item."""
    world = World()
    a, b = await world.item("A"), await world.item("B")
    edge = await world.connect(a, b, since=1999)
    update = UpdateEdge(world.uow, GUARD)
    await update.handle(
        UpdateEdgeCommand(edge_id=edge.id, attributes={"since": 2005}), PERSON
    )
    entry = await world.newest(a)
    await update.handle(
        UpdateEdgeCommand(edge_id=edge.id, attributes={"since": 2010}), PERSON
    )

    outcome = await world.undo.handle(
        UndoItemChangeCommand(item_id=a.id, entry_id=entry.id), PERSON
    )

    assert outcome.restored == ()
    assert outcome.skipped[0].reason is SkipReason.CHANGED_SINCE


async def test_an_added_connection_is_taken_away_and_can_be_brought_back() -> None:
    """Undoing an addition removes it; undoing that removal restores it."""
    world = World()
    a, b = await world.item("A"), await world.item("B")
    edge = await world.connect(a, b)
    added = await world.newest(a)

    removed = await world.undo.handle(
        UndoItemChangeCommand(item_id=b.id, entry_id=added.id), PERSON
    )

    assert removed.reversed
    assert await world.edge(edge) is None
    undo_entry = await world.newest(a)
    assert undo_entry.kind is HistoryKind.CONNECTION_REMOVED
    assert (undo_entry.cause, undo_entry.undoes) == (ChangeCause.UNDO, added.id)

    back = await world.undo.handle(
        UndoItemChangeCommand(item_id=a.id, entry_id=undo_entry.id), PERSON
    )

    assert back.reversed
    assert await world.edge(edge) is not None


async def test_undoing_an_addition_of_a_connection_already_gone_is_reported() -> None:
    """Nothing to take away."""
    world = World()
    a, b = await world.item("A"), await world.item("B")
    edge = await world.connect(a, b)
    added = await world.newest(a)
    await DeleteEdge(world.uow, GUARD).handle(
        DeleteEdgeCommand(edge_id=edge.id), PERSON
    )

    outcome = await world.undo.handle(
        UndoItemChangeCommand(item_id=a.id, entry_id=added.id), PERSON
    )

    assert outcome.skipped[0].reason is SkipReason.CHANGED_SINCE
    assert not outcome.reversed


async def test_a_removed_connection_whose_end_is_gone_is_a_conflict() -> None:
    """The ordinary restore refuses it, and says which item to restore first."""
    world = World()
    a, b = await world.item("A"), await world.item("B")
    edge = await world.connect(a, b)
    await DeleteEdge(world.uow, GUARD).handle(
        DeleteEdgeCommand(edge_id=edge.id), PERSON
    )
    removed = await world.newest(a)
    b.soft_delete()
    await world.repos.nodes.save(b)

    with pytest.raises(ConnectionEndMissingError):
        await world.undo.handle(
            UndoItemChangeCommand(item_id=a.id, entry_id=removed.id), PERSON
        )


async def test_an_entry_of_another_kind_is_not_undoable_here() -> None:
    """The creation of an item has nothing to put back."""
    world = World()
    a = await world.item("A")
    assert world.repos.history is not None
    created = (
        await world.repos.history.list_for_item(a.id, scope=ContentFilter.everyone())
    )[-1]
    with pytest.raises(NotUndoableError):
        await world.undo.handle(
            UndoItemChangeCommand(item_id=a.id, entry_id=created.id), PERSON
        )


async def test_a_bulk_connect_is_undone_by_its_run() -> None:
    """Every connection the run made is taken away."""
    world = World()
    a, b, c = await world.item("A"), await world.item("B"), await world.item("C")
    await CreateEdges(world.uow, GUARD).handle(
        CreateEdgesCommand(source_id=a.id, target_ids=[b.id, c.id], type="owns"),
        PERSON,
    )
    run = (await world.newest(a)).run_id
    assert run is not None

    outcome = await world.undo_run.handle(UndoRunCommand(run_id=run), PERSON)

    assert [item.reversed for item in outcome.items] == [True, True]


async def _edited_run(world: World) -> tuple[Edge, uuid.UUID]:
    """A connection whose detail was changed in a bulk run, and that run."""
    a, b = await world.item("A"), await world.item("B")
    edge = await world.connect(a, b, since=1999)
    run = uuid.uuid7()
    await UpdateEdge(world.uow, GUARD).handle(
        UpdateEdgeCommand(edge_id=edge.id, attributes={"since": 2005}, run_id=run),
        PERSON,
    )
    return edge, run


async def test_a_run_reports_a_connection_that_is_gone() -> None:
    """The edit's connection no longer exists: listed, and the run goes on."""
    world = World()
    edge, run = await _edited_run(world)
    edge.soft_delete()
    await world.repos.edges.save(edge)

    outcome = await world.undo_run.handle(UndoRunCommand(run_id=run), PERSON)

    assert outcome.items[0].skipped[0].reason is SkipReason.NOT_ALLOWED


async def test_a_run_reports_a_conflict_instead_of_stopping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A single undo answers 409; in a run the entry is listed and the rest go on."""
    world = World()
    _, run = await _edited_run(world)

    async def conflict(*args: object, **kwargs: object) -> None:
        raise ConflictError("changed")

    monkeypatch.setattr(UpdateEdge, "handle", conflict, raising=False)
    outcome = await world.undo_run.handle(UndoRunCommand(run_id=run), PERSON)

    assert outcome.items[0].skipped[0].reason is SkipReason.NOT_ALLOWED


async def test_a_file_entry_is_not_undoable_without_the_media_module() -> None:
    """Where no file undo is wired, the entry is listed rather than failing."""
    world = World()
    a = await world.item("A")
    entry = HistoryEntry.for_media(
        uuid.uuid7(),
        a.owner_id,
        (a.id,),
        HistoryKind.MEDIA_ADDED,
        PERSON,
        {"filename": {"new": "a.jpg"}},
        datetime.now(UTC),
    )
    assert world.repos.history is not None
    await world.repos.history.add(entry)

    outcome = await world.undo.handle(
        UndoItemChangeCommand(item_id=a.id, entry_id=entry.id), PERSON
    )

    assert outcome.skipped[0].reason is SkipReason.NOT_UNDOABLE


class _Files:
    """A file undo that reports one file put back."""

    async def undo(
        self, entry: HistoryEntry, actor: Actor, run_id: uuid.UUID | None
    ) -> FileUndone:
        return FileUndone(reversed=True)


async def test_a_file_entry_goes_to_the_file_undo_when_it_is_wired() -> None:
    """The graph hands the entry on and reports what came back."""
    world = World()
    a = await world.item("A")
    entry = HistoryEntry.for_media(
        uuid.uuid7(),
        a.owner_id,
        (a.id,),
        HistoryKind.MEDIA_REMOVED,
        PERSON,
        {"filename": {"old": "a.jpg"}},
        datetime.now(UTC),
    )
    assert world.repos.history is not None
    await world.repos.history.add(entry)
    undoer = EntryUndoer(
        world.uow,
        GUARD,
        update_node=UpdateNode(world.uow, GUARD),
        update_edge=UpdateEdge(world.uow, GUARD),
        delete_edge=DeleteEdge(world.uow, GUARD),
        restore_node=RestoreNode(world.uow, GUARD),
        restore_edge=RestoreEdge(world.uow, GUARD),
        restore_node_type=RestoreNodeType(world.uow, GUARD),
        restore_edge_type=RestoreEdgeType(world.uow, GUARD),
        files=_Files(),
    )

    outcome = await UndoItemChange(world.uow, GUARD, undoer).handle(
        UndoItemChangeCommand(item_id=a.id, entry_id=entry.id), PERSON
    )

    assert outcome.reversed


async def _link_entry(world: World, item: Node) -> HistoryEntry:
    entry = HistoryEntry.for_link(
        uuid.uuid7(),
        item.owner_id,
        item.id,
        HistoryKind.LINK_ADDED,
        PERSON,
        {"provider": {"new": "films"}},
        datetime.now(UTC),
    )
    assert world.repos.history is not None
    await world.repos.history.add(entry)
    return entry


async def test_a_link_entry_is_not_undoable_without_the_enrichment_module() -> None:
    """Where no link undo is wired, the entry is listed rather than failing."""
    world = World()
    a = await world.item("A")
    entry = await _link_entry(world, a)

    outcome = await world.undo.handle(
        UndoItemChangeCommand(item_id=a.id, entry_id=entry.id), PERSON
    )

    assert outcome.skipped[0].reason is SkipReason.NOT_UNDOABLE


async def test_a_link_entry_goes_to_the_link_undo_when_it_is_wired() -> None:
    """The graph hands the entry on and reports what came back."""
    world = World()
    a = await world.item("A")
    entry = await _link_entry(world, a)
    undoer = EntryUndoer(
        world.uow,
        GUARD,
        update_node=UpdateNode(world.uow, GUARD),
        update_edge=UpdateEdge(world.uow, GUARD),
        delete_edge=DeleteEdge(world.uow, GUARD),
        restore_node=RestoreNode(world.uow, GUARD),
        restore_edge=RestoreEdge(world.uow, GUARD),
        restore_node_type=RestoreNodeType(world.uow, GUARD),
        restore_edge_type=RestoreEdgeType(world.uow, GUARD),
        links=_Files(),
    )

    outcome = await UndoItemChange(world.uow, GUARD, undoer).handle(
        UndoItemChangeCommand(item_id=a.id, entry_id=entry.id), PERSON
    )

    assert outcome.reversed
