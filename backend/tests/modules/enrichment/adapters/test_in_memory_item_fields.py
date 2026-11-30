"""The in-memory item reader and writer behave like the real one."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.enrichment.adapters.platform.in_memory_item_fields import (
    InMemoryItemFields,
)
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.errors import ItemNotFoundError
from app.modules.enrichment.domain.review import FieldInfo, ItemChanges, ItemSnapshot
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import StaleVersionError

ME = Actor(id=uuid.UUID(int=1), roles=frozenset({"member"}))
ITEM = uuid.uuid4()
VERSION = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def _items() -> InMemoryItemFields:
    items = InMemoryItemFields()
    items.add(
        ME.id,
        ITEM,
        ItemSnapshot(
            name="Dune",
            description=None,
            tags=["classic"],
            attributes={"pages": 400},
            version=VERSION,
            fields={"name": FieldInfo(kind=TargetKind.TEXT, label="Name")},
        ),
    )
    return items


async def test_a_write_changes_only_what_it_names_and_moves_the_version_on() -> None:
    """What is `None` is left alone."""
    items = _items()

    after = await items.write(
        ITEM,
        ItemChanges(name=None, description="Sand.", tags=None, attributes=None),
        expected_version=VERSION,
        actor=ME,
    )

    assert (after.name, after.description, after.tags) == ("Dune", "Sand.", ["classic"])
    assert after.attributes == {"pages": 400}
    assert after.version > VERSION


async def test_a_write_against_an_old_version_is_refused() -> None:
    """The same rule as the real adapter."""
    items = _items()

    with pytest.raises(StaleVersionError):
        await items.write(
            ITEM,
            ItemChanges(name="x", description=None, tags=None, attributes=None),
            expected_version=VERSION - timedelta(seconds=1),
            actor=ME,
        )


async def test_an_item_that_cannot_be_seen_cannot_be_written() -> None:
    """Scope decides what exists."""
    items = _items()
    stranger = Actor(id=uuid.UUID(int=2), roles=frozenset({"member"}))

    assert await items.get(ITEM, scope=ContentFilter.of(stranger.id)) is None
    with pytest.raises(ItemNotFoundError):
        await items.write(
            ITEM,
            ItemChanges(name="x", description=None, tags=None, attributes=None),
            expected_version=VERSION,
            actor=stranger,
        )
