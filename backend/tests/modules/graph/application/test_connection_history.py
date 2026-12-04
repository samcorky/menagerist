"""Every change to a connection is recorded, and shows on both its items (#1066)."""

import uuid
from typing import TYPE_CHECKING

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)
from app.modules.graph.application.create_edge import CreateEdge, CreateEdgeCommand
from app.modules.graph.application.create_edges import CreateEdges, CreateEdgesCommand
from app.modules.graph.application.create_node import CreateNode, CreateNodeCommand
from app.modules.graph.application.delete_edge import DeleteEdge, DeleteEdgeCommand
from app.modules.graph.application.duplicate_node import (
    DuplicateNode,
    DuplicateNodeCommand,
)
from app.modules.graph.application.update_edge import UpdateEdge, UpdateEdgeCommand
from app.modules.graph.domain.history import ChangeCause, HistoryKind, SubjectKind
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from app.modules.graph.domain.history import HistoryEntry
    from app.modules.graph.domain.node import Node

PERSON = Actor(id=uuid.UUID(int=7), roles=frozenset({"admin"}))
GUARD = InMemoryAccessGuard()


class _NoCompanions:
    async def copy_media(self, *args: object, **kwargs: object) -> None:
        """Nothing to copy."""

    async def copy_collections(self, *args: object, **kwargs: object) -> None:
        """Nothing to copy."""


class World:
    """One in-memory graph, and what has been recorded in it."""

    def __init__(self) -> None:
        self.repos = build_in_memory_graph_repos()
        self.uow = create_in_memory_graph_uow(self.repos)

    async def item(self, name: str) -> Node:
        """Create an item."""
        return await CreateNode(self.uow, GUARD).handle(
            CreateNodeCommand(name=name), PERSON
        )

    async def history(self, node_id: uuid.UUID) -> list[HistoryEntry]:
        """The item's connection entries, newest first."""
        assert self.repos.history is not None
        found = await self.repos.history.list_for_item(
            node_id, scope=ContentFilter.everyone()
        )
        return [e for e in found if e.subject_kind == SubjectKind.CONNECTION]


async def test_connecting_shows_in_both_items_histories() -> None:
    """One entry, concerning both ends, stamped with the connection's own time."""
    world = World()
    signature, person = await world.item("Signature"), await world.item("Val")

    edge = await CreateEdge(world.uow, GUARD).handle(
        CreateEdgeCommand(
            source_id=signature.id,
            target_id=person.id,
            type="signed-by",
            attributes={"year": 2019},
        ),
        PERSON,
    )

    (entry,) = await world.history(signature.id)
    assert [e.id for e in await world.history(person.id)] == [entry.id]
    assert entry.kind == HistoryKind.CONNECTION_ADDED
    assert entry.item_ids == (signature.id, person.id)
    assert entry.changes == {
        "type": {"new": "signed-by"},
        "attributes.year": {"new": 2019},
    }
    assert (entry.cause, entry.at) == (ChangeCause.EDIT, edge.updated_at)


async def test_connecting_several_at_once_groups_them() -> None:
    """The person's own edit, as one run."""
    world = World()
    poster = await world.item("Poster")
    first, second = await world.item("A"), await world.item("B")

    await CreateEdges(world.uow, GUARD).handle(
        CreateEdgesCommand(
            source_id=poster.id, target_ids=[first.id, second.id], type="signed-by"
        ),
        PERSON,
    )

    entries = await world.history(poster.id)
    assert len(entries) == 2
    assert {e.cause for e in entries} == {ChangeCause.EDIT}
    assert len({e.run_id for e in entries}) == 1


async def test_editing_a_connection_records_only_a_real_change() -> None:
    """Old and new for what changed; saving the same details records nothing."""
    world = World()
    a, b = await world.item("A"), await world.item("B")
    edge = await CreateEdge(world.uow, GUARD).handle(
        CreateEdgeCommand(
            source_id=a.id, target_id=b.id, type="by", attributes={"year": 2019}
        ),
        PERSON,
    )
    update = UpdateEdge(world.uow, GUARD)

    await update.handle(
        UpdateEdgeCommand(edge_id=edge.id, attributes={"year": 2019}), PERSON
    )
    changed = await update.handle(
        UpdateEdgeCommand(edge_id=edge.id, attributes={"year": 2020}), PERSON
    )

    entries = await world.history(a.id)
    assert [e.kind for e in entries] == [
        HistoryKind.CONNECTION_UPDATED,
        HistoryKind.CONNECTION_ADDED,
    ]
    assert entries[0].changes == {"attributes.year": {"old": 2019, "new": 2020}}
    assert entries[0].at == changed.updated_at


async def test_removing_a_connection_keeps_what_it_was() -> None:
    """So the entry still reads once the connection is gone."""
    world = World()
    a, b = await world.item("A"), await world.item("B")
    edge = await CreateEdge(world.uow, GUARD).handle(
        CreateEdgeCommand(source_id=a.id, target_id=b.id, type="by"), PERSON
    )

    await DeleteEdge(world.uow, GUARD).handle(
        DeleteEdgeCommand(edge_id=edge.id), PERSON
    )

    removed = (await world.history(b.id))[0]
    assert removed.kind == HistoryKind.CONNECTION_REMOVED
    assert removed.changes == {"type": {"old": "by"}}
    assert removed.at == edge.updated_at


async def test_duplicating_with_connections_records_the_copies() -> None:
    """The copy's connections are new ones."""
    world = World()
    a, b = await world.item("A"), await world.item("B")
    await CreateEdge(world.uow, GUARD).handle(
        CreateEdgeCommand(source_id=a.id, target_id=b.id, type="by"), PERSON
    )

    copy = await DuplicateNode(world.uow, GUARD, _NoCompanions()).handle(
        DuplicateNodeCommand(node_id=a.id, name="A copy", copy_relationships=True),
        PERSON,
    )

    assert [e.kind for e in await world.history(copy.id)] == [
        HistoryKind.CONNECTION_ADDED
    ]
    assert len(await world.history(b.id)) == 2
