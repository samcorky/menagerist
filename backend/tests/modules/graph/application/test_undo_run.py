"""Putting back a whole bulk action, item by item (#1328)."""

import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)
from app.modules.graph.application.create_node import CreateNode, CreateNodeCommand
from app.modules.graph.application.delete_edge import DeleteEdge
from app.modules.graph.application.delete_nodes import DeleteNodes, DeleteNodesCommand
from app.modules.graph.application.restore_edge import RestoreEdge
from app.modules.graph.application.restore_edge_type import RestoreEdgeType
from app.modules.graph.application.restore_node import RestoreNode
from app.modules.graph.application.restore_node_type import RestoreNodeType
from app.modules.graph.application.tag_nodes import TagNodes, TagNodesCommand
from app.modules.graph.application.undo_entry import EntryUndoer
from app.modules.graph.application.undo_run import UndoRun, UndoRunCommand
from app.modules.graph.application.update_edge import UpdateEdge
from app.modules.graph.application.update_node import UpdateNode, UpdateNodeCommand
from app.modules.graph.domain.errors import HistoryEntryNotFoundError
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
)
from app.modules.graph.domain.undo import SkipReason
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    from app.modules.graph.domain.node import Node
    from app.modules.graph.ports.unit_of_work import GraphRepos, GraphUnitOfWork

PERSON = Actor(id=uuid.UUID(int=7), roles=frozenset({"admin"}))
GUARD = InMemoryAccessGuard()


class World:
    """An in-memory graph with a few items and a bulk action to undo."""

    def __init__(self) -> None:
        self.repos: GraphRepos = build_in_memory_graph_repos()
        self.uow: GraphUnitOfWork = create_in_memory_graph_uow(self.repos)
        self.update = UpdateNode(self.uow, GUARD)
        self.undo = UndoRun(
            self.uow,
            GUARD,
            EntryUndoer(
                self.uow,
                GUARD,
                update_node=self.update,
                update_edge=UpdateEdge(self.uow, GUARD),
                delete_edge=DeleteEdge(self.uow, GUARD),
                restore_node=RestoreNode(self.uow, GUARD),
                restore_edge=RestoreEdge(self.uow, GUARD),
                restore_node_type=RestoreNodeType(self.uow, GUARD),
                restore_edge_type=RestoreEdgeType(self.uow, GUARD),
            ),
        )

    async def item(self, name: str) -> Node:
        """Create an item as the person."""
        return await CreateNode(self.uow, GUARD).handle(
            CreateNodeCommand(name=name), PERSON
        )

    async def tag(self, *items: Node, add: list[str]) -> uuid.UUID:
        """Tag items in bulk and return the run id."""
        await TagNodes(self.uow, GUARD).handle(
            TagNodesCommand(node_ids=[item.id for item in items], add=add), PERSON
        )
        return await self.run_of(items[0])

    async def run_of(self, item: Node) -> uuid.UUID:
        """The run id of the item's newest entry."""
        assert self.repos.history is not None
        entry = (
            await self.repos.history.list_for_item(
                item.id, scope=ContentFilter.everyone()
            )
        )[0]
        assert entry.run_id is not None
        return entry.run_id

    async def now(self, item: Node) -> Node | None:
        """The item as stored, or `None` while it is deleted."""
        return await self.repos.nodes.get(item.id, scope=ContentFilter.everyone())


async def test_undoing_a_bulk_tag_removes_the_tag_from_every_item() -> None:
    """One new run holds the undo entries, each naming the one it puts back."""
    world = World()
    a, b = await world.item("A"), await world.item("B")
    run = await world.tag(a, b, add=["bulk"])

    outcome = await world.undo.handle(UndoRunCommand(run_id=run), PERSON)

    assert outcome.run_id == run
    assert {item.subject_id for item in outcome.items} == {a.id, b.id}
    assert all(item.restored == ("tags",) for item in outcome.items)
    for item in (a, b):
        stored = await world.now(item)
        assert stored is not None
        assert stored.tags == []
    assert world.repos.history is not None
    made = await world.repos.history.list_for_run(
        outcome.undo_run_id, scope=ContentFilter.everyone()
    )
    assert len(made) == 2
    assert {e.cause for e in made} == {ChangeCause.UNDO}
    assert {e.undoes for e in made} == {i.entry_id for i in outcome.items}


async def test_an_item_changed_since_keeps_its_value_and_the_rest_are_undone() -> None:
    """Each item is judged on its own."""
    world = World()
    a, b = await world.item("A"), await world.item("B")
    run = await world.tag(a, b, add=["bulk"])
    await world.update.handle(UpdateNodeCommand(node_id=a.id, tags=["mine"]), PERSON)

    outcome = await world.undo.handle(UndoRunCommand(run_id=run), PERSON)

    by_item = {item.subject_id: item for item in outcome.items}
    assert by_item[a.id].restored == ()
    assert by_item[a.id].skipped[0].reason is SkipReason.CHANGED_SINCE
    assert by_item[b.id].restored == ("tags",)
    stored = await world.now(a)
    assert stored is not None
    assert stored.tags == ["mine"]


async def test_undoing_a_bulk_delete_brings_the_items_back() -> None:
    """Through the ordinary restore, recorded as an undo of the delete."""
    world = World()
    a, b = await world.item("A"), await world.item("B")
    await DeleteNodes(world.uow, GUARD).handle(
        DeleteNodesCommand(node_ids=[a.id, b.id]), PERSON
    )
    assert await world.now(a) is None
    assert world.repos.history is not None
    deleted = next(
        e
        for e in await world.repos.history.list_for_item(
            a.id, scope=ContentFilter.everyone()
        )
        if e.kind is HistoryKind.ITEM_DELETED
    )
    assert deleted.run_id is not None

    outcome = await world.undo.handle(UndoRunCommand(run_id=deleted.run_id), PERSON)

    assert all(item.reversed for item in outcome.items)
    assert await world.now(a) is not None
    assert await world.now(b) is not None
    restored = [
        e
        for e in await world.repos.history.list_for_item(
            a.id, scope=ContentFilter.everyone()
        )
        if e.kind is HistoryKind.ITEM_RESTORED
    ]
    assert (restored[0].cause, restored[0].undoes) == (
        ChangeCause.UNDO,
        deleted.id,
    )


async def test_an_item_that_cannot_be_put_back_does_not_stop_the_rest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A refusal is reported for that entry only."""
    world = World()
    a, b = await world.item("A"), await world.item("B")
    run = await world.tag(a, b, add=["bulk"])
    real = world.update.handle
    calls: list[uuid.UUID] = []

    async def flaky(command: UpdateNodeCommand, actor: Actor) -> Node:
        calls.append(command.node_id)
        if len(calls) == 1:
            raise ValidationError("no longer valid")
        return await real(command, actor)

    monkeypatch.setattr(world.update, "handle", flaky)
    outcome = await world.undo.handle(UndoRunCommand(run_id=run), PERSON)

    reasons = sorted(
        item.skipped[0].reason.value for item in outcome.items if item.skipped
    )
    assert reasons == ["not_allowed"]
    assert sum(1 for item in outcome.items if item.restored) == 1


async def test_the_changes_of_one_group_are_undone_together() -> None:
    """A group is found as a run is, though its entries are not a bulk run's."""
    world = World()
    a = await world.item("A")
    group = uuid.uuid7()
    await world.update.handle(
        UpdateNodeCommand(
            node_id=a.id,
            name="B",
            cause=ChangeCause.ENRICHMENT,
            group_id=group,
        ),
        PERSON,
    )
    assert world.repos.history is not None
    (entry,) = await world.repos.history.list_for_run(
        group, scope=ContentFilter.everyone()
    )
    assert (entry.run_id, entry.group_id) == (None, group)

    outcome = await world.undo.handle(UndoRunCommand(run_id=group), PERSON)

    assert [item.restored for item in outcome.items] == [("name",)]
    assert (await world.now(a)).name == "A"  # type: ignore[union-attr]


async def test_other_kinds_of_entry_in_a_run_are_reported_not_undoable() -> None:
    """Connections and the rest have their own undo; here they are listed."""
    world = World()
    a = await world.item("A")
    run = uuid.uuid7()
    entry = HistoryEntry.for_item(
        a, HistoryKind.ITEM_CREATED, PERSON, cause=ChangeCause.BULK, run_id=run
    )
    other = HistoryEntry.for_item(
        a, HistoryKind.ITEM_UPDATED, PERSON, cause=ChangeCause.BULK, run_id=run
    )
    other.subject_kind = SubjectKind.CONNECTION
    assert world.repos.history is not None
    await world.repos.history.add(entry)
    await world.repos.history.add(other)

    outcome = await world.undo.handle(UndoRunCommand(run_id=run), PERSON)

    assert [i.skipped[0].reason for i in outcome.items] == [SkipReason.NOT_UNDOABLE] * 2


async def test_an_entry_for_an_item_that_is_gone_is_reported() -> None:
    """Nothing to put the value back on."""
    world = World()
    a = await world.item("A")
    run = uuid.uuid7()
    ghost = HistoryEntry.for_item(
        a,
        HistoryKind.ITEM_UPDATED,
        PERSON,
        {"tags": {"new": ["x"]}},
        cause=ChangeCause.BULK,
        run_id=run,
    )
    ghost.subject_id = uuid.uuid7()
    assert world.repos.history is not None
    await world.repos.history.add(ghost)

    outcome = await world.undo.handle(UndoRunCommand(run_id=run), PERSON)

    assert outcome.items[0].skipped[0].reason is SkipReason.NOT_ALLOWED


async def test_an_unknown_run_is_not_found() -> None:
    """Including one that belongs to someone else."""
    world = World()
    with pytest.raises(HistoryEntryNotFoundError):
        await world.undo.handle(UndoRunCommand(run_id=uuid.uuid7()), PERSON)


async def test_an_item_whose_values_already_match_is_left_without_an_update() -> None:
    """Nothing to put back means no write."""
    world = World()
    a = await world.item("A")
    run = await world.tag(a, add=["bulk"])
    await world.undo.handle(UndoRunCommand(run_id=run), PERSON)

    outcome = await world.undo.handle(UndoRunCommand(run_id=run), PERSON)

    assert outcome.items[0].restored == ()
    assert outcome.items[0].skipped[0].reason is SkipReason.CHANGED_SINCE
