"""Putting back what an earlier change to an item changed (#1328)."""

import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)
from app.modules.graph.application.create_node import CreateNode, CreateNodeCommand
from app.modules.graph.application.delete_edge import DeleteEdge
from app.modules.graph.application.restore_edge import RestoreEdge
from app.modules.graph.application.restore_edge_type import RestoreEdgeType
from app.modules.graph.application.restore_node import RestoreNode
from app.modules.graph.application.restore_node_type import RestoreNodeType
from app.modules.graph.application.undo_entry import EntryUndoer
from app.modules.graph.application.undo_item_change import (
    UndoItemChange,
    UndoItemChangeCommand,
    UndoOutcome,
)
from app.modules.graph.application.update_edge import UpdateEdge
from app.modules.graph.application.update_node import UpdateNode, UpdateNodeCommand
from app.modules.graph.domain.errors import (
    HistoryEntryNotFoundError,
    NodeNotFoundError,
    NotUndoableError,
)
from app.modules.graph.domain.history import ChangeCause, HistoryEntry, HistoryKind
from app.modules.graph.domain.undo import SkipReason
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ForbiddenError, StaleVersionError, ValidationError

if TYPE_CHECKING:
    from app.modules.graph.domain.node import Node
    from app.modules.graph.ports.unit_of_work import GraphRepos, GraphUnitOfWork

PERSON = Actor(id=uuid.UUID(int=7), roles=frozenset({"admin"}))
STRANGER = Actor(id=uuid.UUID(int=8), roles=frozenset())
GUARD = InMemoryAccessGuard()


class World:
    """One in-memory graph with an item to change and undo."""

    def __init__(self) -> None:
        self.repos: GraphRepos = build_in_memory_graph_repos()
        self.uow: GraphUnitOfWork = create_in_memory_graph_uow(self.repos)
        self.update_use_case = UpdateNode(self.uow, GUARD)
        self.undo_use_case = UndoItemChange(
            self.uow,
            GUARD,
            EntryUndoer(
                self.uow,
                GUARD,
                update_node=self.update_use_case,
                update_edge=UpdateEdge(self.uow, GUARD),
                delete_edge=DeleteEdge(self.uow, GUARD),
                restore_node=RestoreNode(self.uow, GUARD),
                restore_edge=RestoreEdge(self.uow, GUARD),
                restore_node_type=RestoreNodeType(self.uow, GUARD),
                restore_edge_type=RestoreEdgeType(self.uow, GUARD),
            ),
        )

    async def item(self, **fields: object) -> Node:
        """Create an item as the person."""
        command = CreateNodeCommand(name="Alien", **fields)  # type: ignore[arg-type]
        return await CreateNode(self.uow, GUARD).handle(command, PERSON)

    async def change(self, node: Node, **changes: object) -> HistoryEntry:
        """Update the item and return the entry that recorded it."""
        command = UpdateNodeCommand(node_id=node.id, **changes)  # type: ignore[arg-type]
        await self.update_use_case.handle(command, PERSON)
        return (await self.history(node))[0]

    async def history(self, node: Node) -> list[HistoryEntry]:
        """Newest first."""
        assert self.repos.history is not None
        return await self.repos.history.list_for_item(
            node.id, scope=ContentFilter.everyone()
        )

    async def undo(
        self,
        node: Node,
        entry: HistoryEntry,
        fields: tuple[str, ...] | None = None,
        actor: Actor = PERSON,
    ) -> UndoOutcome:
        """Undo the entry as `actor`."""
        return await self.undo_use_case.handle(
            UndoItemChangeCommand(item_id=node.id, entry_id=entry.id, fields=fields),
            actor,
        )

    async def now(self, node: Node) -> Node:
        """The item as stored."""
        found = await self.repos.nodes.get(node.id, scope=ContentFilter.everyone())
        assert found is not None
        return found


async def test_undoing_puts_the_old_values_back_as_a_new_entry() -> None:
    """The undo names the entry it undoes, and nothing is rewritten."""
    world = World()
    item = await world.item(tags=["a"], attributes={"year": 1979})
    entry = await world.change(
        item, name="Aliens", tags=["b"], attributes={"year": 1986}
    )

    outcome = await world.undo(item, entry)

    assert set(outcome.restored) == {"name", "tags", "attributes.year"}
    assert outcome.skipped == ()
    stored = await world.now(item)
    assert (stored.name, stored.tags, stored.attributes) == (
        "Alien",
        ["a"],
        {"year": 1979},
    )
    newest, *older = await world.history(item)
    assert newest.kind is HistoryKind.ITEM_UPDATED
    assert (newest.cause, newest.undoes, newest.run_id) == (
        ChangeCause.UNDO,
        entry.id,
        None,
    )
    assert entry in older
    assert newest.changes["name"] == {"old": "Aliens", "new": "Alien"}


async def test_a_field_changed_since_is_left_and_reported() -> None:
    """Only what still stands is put back."""
    world = World()
    item = await world.item()
    entry = await world.change(item, name="Aliens", description="Sequel")
    await world.change(item, name="Predator")

    outcome = await world.undo(item, entry)

    assert outcome.restored == ("description",)
    assert [(s.field, s.reason) for s in outcome.skipped] == [
        ("name", SkipReason.CHANGED_SINCE)
    ]
    stored = await world.now(item)
    assert (stored.name, stored.description) == ("Predator", "")


async def test_only_the_named_fields_are_put_back() -> None:
    """The rest stay as they are."""
    world = World()
    item = await world.item()
    entry = await world.change(item, name="Aliens", description="Sequel")

    outcome = await world.undo(item, entry, ("name",))

    assert outcome.restored == ("name",)
    assert (await world.now(item)).description == "Sequel"


async def test_an_added_value_is_taken_away_and_a_type_is_cleared() -> None:
    """No old value means it was not there before."""
    world = World()
    item = await world.item()
    entry = await world.change(item, type="film", attributes={"year": 1979})

    await world.undo(item, entry)

    stored = await world.now(item)
    assert (stored.type, stored.attributes) == (None, {})


async def test_a_removed_description_and_tags_are_emptied_again() -> None:
    """Fields that were empty before are emptied, not left."""
    world = World()
    item = await world.item()
    entry = await world.change(item, description="d", tags=["x"])

    await world.undo(item, entry)

    stored = await world.now(item)
    assert (stored.description, stored.tags) == ("", [])


async def test_undoing_twice_does_nothing_the_second_time() -> None:
    """The fields no longer hold what the entry made them."""
    world = World()
    item = await world.item()
    entry = await world.change(item, name="Aliens")
    await world.undo(item, entry)

    outcome = await world.undo(item, entry)

    assert outcome.restored == ()
    assert outcome.skipped[0].reason is SkipReason.CHANGED_SINCE
    assert len(await world.history(item)) == 3


async def test_an_undo_can_itself_be_undone() -> None:
    """It is an ordinary change."""
    world = World()
    item = await world.item()
    entry = await world.change(item, name="Aliens")
    await world.undo(item, entry)
    undo_entry = (await world.history(item))[0]

    await world.undo(item, undo_entry)

    assert (await world.now(item)).name == "Aliens"


async def test_a_creation_is_not_undoable() -> None:
    """Only a change to an item's details can be put back."""
    world = World()
    item = await world.item()
    created = (await world.history(item))[-1]

    with pytest.raises(NotUndoableError):
        await world.undo(item, created)


async def test_an_unknown_entry_or_another_items_is_not_found() -> None:
    """The route's item must be the entry's."""
    world = World()
    item = await world.item()
    other = await world.item()
    entry = await world.change(item, name="Aliens")

    with pytest.raises(HistoryEntryNotFoundError):
        await world.undo(
            item, HistoryEntry.for_item(item, HistoryKind.ITEM_UPDATED, PERSON)
        )
    with pytest.raises(HistoryEntryNotFoundError):
        await world.undo(other, entry)


async def test_someone_who_cannot_modify_the_item_cannot_undo() -> None:
    """The same rule as editing."""
    world = World()
    item = await world.item()
    entry = await world.change(item, name="Aliens")

    with pytest.raises((ForbiddenError, NodeNotFoundError, HistoryEntryNotFoundError)):
        await world.undo(item, entry, actor=STRANGER)
    assert (await world.now(item)).name == "Aliens"


async def test_a_value_that_no_longer_validates_is_reported_not_allowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The rest of the undo is refused with it, and the item is untouched."""
    world = World()
    item = await world.item()
    entry = await world.change(item, name="Aliens")
    monkeypatch.setattr(world.update_use_case, "handle", _refuse)

    outcome = await world.undo(item, entry)

    assert outcome.restored == ()
    assert outcome.skipped[0].reason is SkipReason.NOT_ALLOWED


async def test_an_item_that_moved_on_meanwhile_is_a_conflict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The update checks the version it planned against."""
    world = World()
    item = await world.item()
    entry = await world.change(item, name="Aliens")

    async def stale(command: UpdateNodeCommand, actor: Actor) -> Node:
        raise StaleVersionError("changed")

    monkeypatch.setattr(world.update_use_case, "handle", stale)
    with pytest.raises(StaleVersionError):
        await world.undo(item, entry)


async def test_undo_by_the_person_counts_as_their_own_edit() -> None:
    """It is not news to them, unlike an undo of a whole run."""
    world = World()
    item = await world.item()
    entry = await world.change(item, name="Aliens")

    await world.undo(item, entry)

    assert (await world.now(item)).edited_at == (await world.now(item)).updated_at


async def _refuse(command: UpdateNodeCommand, actor: Actor) -> Node:
    raise ValidationError("no longer valid")


def _schema(*keys: str) -> dict[str, object]:
    return {
        "type": "object",
        "properties": {
            key: {"type": "string", "x-menagerist": {"kind": "text"}} for key in keys
        },
    }


async def test_an_items_own_fields_can_be_put_back() -> None:
    """A schema that was there before comes back whole."""
    world = World()
    item = await world.item(extra_schema=_schema("rating"))
    entry = await world.change(item, extra_schema=_schema("rating", "grade"))

    outcome = await world.undo(item, entry)

    assert outcome.restored == ("extra_schema",)
    assert (await world.now(item)).extra_schema == _schema("rating")


async def test_an_entry_whose_item_is_gone_is_reported_not_allowed() -> None:
    """History can outlive nothing it is about, but the check is still there."""
    world = World()
    ghost = uuid.uuid7()
    node = await world.item()
    orphan = HistoryEntry.for_item(
        node,
        HistoryKind.ITEM_UPDATED,
        PERSON,
        {"name": {"old": "A", "new": "B"}},
    )
    orphan.subject_id = ghost
    orphan.item_ids = (ghost,)
    assert world.repos.history is not None
    await world.repos.history.add(orphan)

    outcome = await world.undo_use_case.handle(
        UndoItemChangeCommand(item_id=ghost, entry_id=orphan.id), PERSON
    )

    assert outcome.skipped[0].reason is SkipReason.NOT_ALLOWED
