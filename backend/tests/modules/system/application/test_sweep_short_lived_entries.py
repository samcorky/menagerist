"""SweepShortLivedEntries: empty the short-lived store of what has expired."""

from datetime import UTC, datetime, timedelta

import time_machine

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.system.application.sweep_short_lived_entries import (
    SweepShortLivedEntries,
    SweepShortLivedEntriesCommand,
)
from app.shared_kernel.access import System
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.short_lived_store import InMemoryShortLivedStore

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


async def test_it_removes_the_entries_that_have_expired_and_says_how_many() -> None:
    """Only the expired go; what is still live stays, and a second sweep finds none."""
    store = InMemoryShortLivedStore()
    use_case = SweepShortLivedEntries(get_access_guard(), store)
    with time_machine.travel(NOW, tick=False) as clock:
        await store.put("n", "short", 1, ttl=timedelta(minutes=1))
        await store.put("n", "long", 2, ttl=timedelta(hours=1))
        clock.move_to(NOW + timedelta(minutes=5), tick=False)

        removed = await use_case.handle(SweepShortLivedEntriesCommand(), SYSTEM_ACTOR)
        again = await use_case.handle(SweepShortLivedEntriesCommand(), SYSTEM_ACTOR)

        assert removed == 1
        assert again == 0
        assert await store.get("n", "long") == 2


async def test_an_empty_store_sweeps_nothing() -> None:
    """Nothing to remove is not an error."""
    use_case = SweepShortLivedEntries(get_access_guard(), InMemoryShortLivedStore())

    assert await use_case.handle(SweepShortLivedEntriesCommand(), SYSTEM_ACTOR) == 0
    assert SweepShortLivedEntries.access == System()
