"""An item knows when its owner last worked on it (#1067)."""

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)
from app.modules.graph.application.create_edges import CreateEdges, CreateEdgesCommand
from app.modules.graph.application.create_node import CreateNode, CreateNodeCommand
from app.modules.graph.application.tag_nodes import TagNodes, TagNodesCommand
from app.modules.graph.application.update_node import UpdateNode, UpdateNodeCommand
from app.modules.graph.domain.history import ChangeCause, counts_as_own_edit
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from app.modules.graph.domain.node import Node

PERSON = Actor(id=uuid.UUID(int=7), roles=frozenset({"admin"}))
GUARD = InMemoryAccessGuard()
PAST = datetime(2020, 1, 1, tzinfo=UTC)


def test_what_counts_as_the_persons_own_edit() -> None:
    """Their edits, and an enrichment of one item; never a bulk or system change."""
    run = uuid.uuid7()

    assert counts_as_own_edit(ChangeCause.EDIT, None)
    assert counts_as_own_edit(ChangeCause.EDIT, run)
    assert counts_as_own_edit(ChangeCause.ENRICHMENT, None)
    assert not counts_as_own_edit(ChangeCause.ENRICHMENT, run)
    for cause in (ChangeCause.BULK, ChangeCause.IMPORT, ChangeCause.SYSTEM):
        assert not counts_as_own_edit(cause, None)


class World:
    """One in-memory graph."""

    def __init__(self) -> None:
        self.repos = build_in_memory_graph_repos()
        self.uow = create_in_memory_graph_uow(self.repos)
        self.scope = ContentFilter.everyone()

    async def item(self, **fields: object) -> Node:
        """Create an item."""
        command = CreateNodeCommand(name="Alien", **fields)  # type: ignore[arg-type]
        return await CreateNode(self.uow, GUARD).handle(command, PERSON)

    async def update(self, node: Node, **changes: object) -> Node:
        """Update an item."""
        command = UpdateNodeCommand(node_id=node.id, **changes)  # type: ignore[arg-type]
        return await UpdateNode(self.uow, GUARD).handle(command, PERSON)


async def test_a_new_item_was_edited_when_it_was_made() -> None:
    """Creating it is the person's work."""
    item = await World().item()

    assert item.edited_at == item.updated_at


async def test_an_imported_item_has_not_been_edited() -> None:
    """Nobody has opened it yet."""
    item = await World().item(cause=ChangeCause.IMPORT)

    assert item.edited_at is None


async def test_an_edit_moves_it_and_a_bulk_change_does_not() -> None:
    """Bulk tagging changes the item without the person working on it."""
    world = World()
    item = await world.item()
    item.edited_at = PAST

    await TagNodes(world.uow, GUARD).handle(
        TagNodesCommand(node_ids=[item.id], add=["seen"]), PERSON
    )
    after_bulk = item.edited_at
    await world.update(item, name="Aliens")

    assert after_bulk == PAST
    assert item.edited_at == item.updated_at


async def test_saving_without_a_change_does_not_move_it() -> None:
    """Nothing was edited."""
    world = World()
    item = await world.item()
    item.edited_at = PAST

    await world.update(item, name="Alien")

    assert item.edited_at == PAST


async def test_connecting_counts_for_the_item_it_was_added_from_only() -> None:
    """Connecting many signatures to a poster is work on one item, not on all."""
    world = World()
    poster, first, second = await world.item(), await world.item(), await world.item()
    for item in (poster, first, second):
        item.edited_at = PAST
        await world.repos.nodes.mark_edited(item.id, PAST, scope=world.scope)

    await CreateEdges(world.uow, GUARD).handle(
        CreateEdgesCommand(
            source_id=poster.id,
            target_ids=[first.id, second.id],
            type="signature",
            reverse=True,
        ),
        PERSON,
    )

    stored = [
        await world.repos.nodes.get(i.id, scope=world.scope)
        for i in (poster, first, second)
    ]
    assert stored[0] is not None
    assert stored[0].edited_at != PAST
    assert [n.edited_at for n in stored[1:] if n is not None] == [PAST, PAST]
