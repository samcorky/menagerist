"""What one change to an item or connection is recorded as."""

import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
    connection_values,
    item_values,
)
from app.modules.graph.domain.node import Node
from app.shared_kernel.actor import Actor
from app.shared_kernel.changes import changes_between

OWNER = uuid.uuid7()
PERSON = Actor(id=OWNER)

if TYPE_CHECKING:
    from collections.abc import Callable


def _item(**overrides: object) -> Node:
    values: dict[str, object] = {"owner_id": OWNER, "name": "Val Kilmer"}
    values.update(overrides)
    return Node.create(**values)  # type: ignore[arg-type]


def test_an_items_values_are_flat_with_a_key_per_field() -> None:
    """Each field of the item's own is told apart; empty ones are left out."""
    item = _item(type="person", tags=["actor"], attributes={"nickname": "Iceman"})

    assert item_values(item) == {
        "name": "Val Kilmer",
        "type": "person",
        "tags": ["actor"],
        "attributes.nickname": "Iceman",
    }


def test_an_item_entry_says_who_why_and_which_item() -> None:
    """The entry belongs to the item's owner, whoever made the change."""
    item = _item()
    other = Actor(id=uuid.uuid7(), grants=frozenset({"item.write"}))
    run = uuid.uuid7()

    entry = HistoryEntry.for_item(
        item,
        HistoryKind.ITEM_UPDATED,
        other,
        {"name": {"old": "Val", "new": "Val Kilmer"}},
        cause=ChangeCause.BULK,
        run_id=run,
    )

    assert (entry.subject_kind, entry.subject_id) == (SubjectKind.ITEM, item.id)
    assert entry.item_ids == (item.id,)
    assert (entry.owner_id, entry.actor_id, entry.via_token) == (OWNER, other.id, True)
    assert (entry.cause, entry.run_id) == (ChangeCause.BULK, run)


def test_a_connection_entry_concerns_both_its_items() -> None:
    """So it shows in the history of each."""
    first, second = uuid.uuid7(), uuid.uuid7()
    edge = Edge.create(
        owner_id=OWNER, source_id=first, target_id=second, type="signed-by"
    )

    entry = HistoryEntry.for_connection(
        edge,
        HistoryKind.CONNECTION_ADDED,
        PERSON,
        changes_between({}, connection_values(edge)),
    )

    assert entry.subject_kind == SubjectKind.CONNECTION
    assert entry.item_ids == (first, second)
    assert entry.changes == {"type": {"new": "signed-by"}}
    assert (entry.cause, entry.via_token, entry.run_id) == (
        ChangeCause.EDIT,
        False,
        None,
    )


@pytest.mark.parametrize(
    "change",
    [
        lambda item: item.update(name="Val Edward Kilmer"),
        lambda item: item.soft_delete(),
        lambda item: item.restore(),
    ],
    ids=["updated", "deleted", "restored"],
)
def test_an_entry_is_stamped_with_the_items_own_time(
    change: Callable[[Node], None],
) -> None:
    """Copied, not read from the clock again, so the two are always the same."""
    item = _item()
    change(item)

    entry = HistoryEntry.for_item(item, HistoryKind.ITEM_UPDATED, PERSON)

    assert entry.at == item.updated_at


def test_an_entry_is_stamped_with_the_connections_own_time() -> None:
    """The same rule for a connection."""
    edge = Edge.create(
        owner_id=OWNER, source_id=uuid.uuid7(), target_id=uuid.uuid7(), type="by"
    )
    edge.soft_delete()

    entry = HistoryEntry.for_connection(edge, HistoryKind.CONNECTION_REMOVED, PERSON)

    assert entry.at == edge.updated_at
