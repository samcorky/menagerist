"""Keeping what is needed to undo an apply, and reading it back safely."""

import uuid
from datetime import UTC, datetime
from typing import cast

from app.modules.enrichment.application.undo_store import (
    UNDO_NAMESPACE,
    UNDO_WINDOW,
    forget,
    keep,
    recall,
)
from app.modules.enrichment.domain.review import ItemChanges
from app.modules.enrichment.domain.undo import UndoRecord
from app.shared_kernel.short_lived_store import (
    InMemoryShortLivedStore,
    ShortLivedStore,
    ShortLivedStoreError,
)

RECORD = UndoRecord(
    owner_id=uuid.uuid4(),
    item_id=uuid.uuid4(),
    provider="films",
    version=datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
    changes=ItemChanges(name="Matrix", description=None, tags=None, attributes=None),
    link=None,
)


class _DownStore:
    async def get(self, *args: object, **kwargs: object) -> None:
        raise ShortLivedStoreError("down")

    async def delete(self, *args: object, **kwargs: object) -> None:
        raise ShortLivedStoreError("down")


async def test_a_kept_record_is_read_back_and_can_be_forgotten() -> None:
    """The round trip, and that forgetting makes it gone."""
    store = InMemoryShortLivedStore()

    token = await keep(store, RECORD)

    assert token is not None
    assert await recall(store, token) == RECORD
    await forget(store, token)
    assert await recall(store, token) is None


async def test_a_token_that_was_never_kept_recalls_nothing() -> None:
    """No such record is the same as an expired one."""
    assert await recall(InMemoryShortLivedStore(), "nothing") is None


async def test_a_value_that_is_not_a_record_recalls_nothing() -> None:
    """A store entry that is not what was written is not an undo."""
    store = InMemoryShortLivedStore()
    await store.put(UNDO_NAMESPACE, "text", "not a record", ttl=UNDO_WINDOW)
    await store.put(UNDO_NAMESPACE, "partial", {"owner_id": "x"}, ttl=UNDO_WINDOW)
    await store.put(
        UNDO_NAMESPACE,
        "garbled",
        {**RECORD.to_json(), "version": "not a date"},
        ttl=UNDO_WINDOW,
    )

    assert await recall(store, "text") is None
    assert await recall(store, "partial") is None
    assert await recall(store, "garbled") is None


async def test_a_store_that_is_down_recalls_nothing_and_forgets_quietly() -> None:
    """Neither reading nor forgetting raises when the store is not there."""
    down = cast("ShortLivedStore", _DownStore())

    assert await recall(down, "token") is None
    await forget(down, "token")
