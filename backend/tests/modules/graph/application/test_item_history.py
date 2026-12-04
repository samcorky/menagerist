"""Every change to an item is recorded in the same unit of work (#1066)."""

import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)
from app.modules.graph.application.create_node import CreateNode, CreateNodeCommand
from app.modules.graph.application.delete_node import DeleteNode, DeleteNodeCommand
from app.modules.graph.application.delete_nodes import DeleteNodes, DeleteNodesCommand
from app.modules.graph.application.purge_node import PurgeNode, PurgeNodeCommand
from app.modules.graph.application.restore_node import RestoreNode, RestoreNodeCommand
from app.modules.graph.application.tag_nodes import TagNodes, TagNodesCommand
from app.modules.graph.application.update_node import UpdateNode, UpdateNodeCommand
from app.modules.graph.domain.history import ChangeCause, HistoryKind
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR, Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import StaleVersionError

if TYPE_CHECKING:
    from app.modules.graph.domain.history import HistoryEntry
    from app.modules.graph.domain.node import Node
    from app.modules.graph.ports.unit_of_work import GraphRepos, GraphUnitOfWork

PERSON = Actor(id=uuid.UUID(int=7), roles=frozenset({"admin"}))
GUARD = InMemoryAccessGuard()


class World:
    """One in-memory graph, and what has been recorded in it."""

    def __init__(self) -> None:
        self.repos: GraphRepos = build_in_memory_graph_repos()
        self.uow: GraphUnitOfWork = create_in_memory_graph_uow(self.repos)

    async def item(self, name: str = "Alien", **fields: object) -> Node:
        """Create an item as the person."""
        command = CreateNodeCommand(name=name, **fields)  # type: ignore[arg-type]
        return await CreateNode(self.uow, GUARD).handle(command, PERSON)

    async def update(self, node: Node, **changes: object) -> Node:
        """Update an item as the person."""
        command = UpdateNodeCommand(node_id=node.id, **changes)  # type: ignore[arg-type]
        return await UpdateNode(self.uow, GUARD).handle(command, PERSON)

    async def history(self, node: Node) -> list[HistoryEntry]:
        """Newest first."""
        assert self.repos.history is not None
        return await self.repos.history.list_for_item(
            node.id, scope=ContentFilter.everyone()
        )


async def test_creating_an_item_records_every_value_as_new() -> None:
    """With the item's own time, and as the person's edit."""
    world = World()
    item = await world.item(tags=["horror"])

    (entry,) = await world.history(item)

    assert entry.kind == HistoryKind.ITEM_CREATED
    assert entry.changes == {"name": {"new": "Alien"}, "tags": {"new": ["horror"]}}
    assert (entry.actor_id, entry.cause) == (PERSON.id, ChangeCause.EDIT)
    assert entry.at == item.updated_at


async def test_updating_records_only_what_changed() -> None:
    """Old and new, stamped with the item's new time."""
    world = World()
    item = await world.item(attributes={"year": 1979, "seen": True})

    updated = await world.update(
        item, name="Aliens", attributes={"year": 1986, "seen": True}
    )

    entry = (await world.history(item))[0]
    assert entry.kind == HistoryKind.ITEM_UPDATED
    assert entry.changes == {
        "name": {"old": "Alien", "new": "Aliens"},
        "attributes.year": {"old": 1979, "new": 1986},
    }
    assert entry.at == updated.updated_at


async def test_an_update_carries_its_cause() -> None:
    """So an enrichment is told apart from the person's own edit."""
    world = World()
    item = await world.item()

    await world.update(item, description="From a source", cause=ChangeCause.ENRICHMENT)

    assert (await world.history(item))[0].cause == ChangeCause.ENRICHMENT


async def test_saving_without_a_change_records_nothing() -> None:
    """The time stays, so there is nothing to match it."""
    world = World()
    item = await world.item()

    saved = await world.update(item, name="Alien")

    (only,) = await world.history(item)
    assert only.at == saved.updated_at


async def test_a_favourite_is_not_a_change_to_the_item() -> None:
    """It belongs to one person, not to the item."""
    world = World()
    item = await world.item()

    await world.update(item, favourite=True)

    assert len(await world.history(item)) == 1


async def test_a_refused_update_records_nothing() -> None:
    """History is only of what happened."""
    world = World()
    item = await world.item()

    with pytest.raises(StaleVersionError):
        await world.update(item, name="Aliens", expected_version=item.created_at.min)

    assert len(await world.history(item)) == 1


async def test_deleting_and_restoring_record_the_event() -> None:
    """No values to list; each is stamped with the item's time then."""
    world = World()
    item = await world.item()

    await DeleteNode(world.uow, GUARD).handle(
        DeleteNodeCommand(node_id=item.id), PERSON
    )
    deleted = (await world.history(item))[0]
    deleted_at = item.updated_at
    await RestoreNode(world.uow, GUARD).handle(
        RestoreNodeCommand(node_id=item.id), PERSON
    )
    restored = (await world.history(item))[0]

    assert (deleted.kind, deleted.changes, deleted.at) == (
        HistoryKind.ITEM_DELETED,
        {},
        deleted_at,
    )
    assert (restored.kind, restored.at) == (HistoryKind.ITEM_RESTORED, item.updated_at)


async def test_a_bulk_delete_is_one_run() -> None:
    """One entry per item, grouped, and not the person's edit of each."""
    world = World()
    first, second = await world.item(), await world.item("Heat")

    await DeleteNodes(world.uow, GUARD).handle(
        DeleteNodesCommand(node_ids=[first.id, second.id]), PERSON
    )

    entries = [(await world.history(item))[0] for item in (first, second)]
    assert {e.cause for e in entries} == {ChangeCause.BULK}
    assert len({e.run_id for e in entries}) == 1
    assert entries[0].run_id is not None


async def test_bulk_tagging_records_each_item_that_changed_in_one_run() -> None:
    """An item that already had the tag is left alone."""
    world = World()
    plain, tagged = await world.item(), await world.item("Heat", tags=["seen"])

    await TagNodes(world.uow, GUARD).handle(
        TagNodesCommand(node_ids=[plain.id, tagged.id], add=["seen"]), PERSON
    )

    entry = (await world.history(plain))[0]
    assert (entry.cause, entry.changes) == (
        ChangeCause.BULK,
        {"tags": {"new": ["seen"]}},
    )
    assert entry.at == plain.updated_at
    assert len(await world.history(tagged)) == 1


async def test_deleting_for_good_removes_the_items_history() -> None:
    """Nothing of it is left behind."""
    world = World()
    item = await world.item()

    await PurgeNode(world.uow, GUARD).handle(
        PurgeNodeCommand(node_id=item.id), SYSTEM_ACTOR
    )

    assert await world.history(item) == []
