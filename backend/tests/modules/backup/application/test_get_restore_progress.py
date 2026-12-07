"""The first-run page reads a restore's progress without an account."""

from datetime import UTC, datetime, timedelta

import pytest
import time_machine

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.backup.adapters.storage.in_memory_progress_store import (
    InMemoryProgressStore,
)
from app.modules.backup.application.get_restore_progress import (
    RESTORE_PROGRESS_MAX_AGE,
    GetRestoreProgress,
    GetRestoreProgressQuery,
)
from app.modules.backup.domain.errors import RestoreProgressNotFoundError
from app.shared_kernel.actor import ANONYMOUS_ACTOR
from app.shared_kernel.progress import ProgressSnapshot

SNAPSHOT = ProgressSnapshot(phases=(), message=None, percent=50, outcome="running")
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


async def test_an_anonymous_caller_gets_the_stored_snapshot() -> None:
    """The page has no account yet, so the query is public."""
    store = InMemoryProgressStore()
    await store.write(SNAPSHOT)
    result = await GetRestoreProgress(store, get_access_guard()).handle(
        GetRestoreProgressQuery(), ANONYMOUS_ACTOR
    )
    assert result is SNAPSHOT


async def test_no_snapshot_is_not_found() -> None:
    """Nothing reported means there is nothing to show."""
    with pytest.raises(RestoreProgressNotFoundError):
        await GetRestoreProgress(InMemoryProgressStore(), get_access_guard()).handle(
            GetRestoreProgressQuery(), ANONYMOUS_ACTOR
        )


async def test_an_expired_snapshot_is_not_found() -> None:
    """A finished restore stays readable for a few minutes, then goes."""
    store = InMemoryProgressStore()
    with time_machine.travel(NOW, tick=False) as clock:
        await store.write(SNAPSHOT)
        clock.move_to(NOW + RESTORE_PROGRESS_MAX_AGE + timedelta(seconds=1), tick=False)
        with pytest.raises(RestoreProgressNotFoundError):
            await GetRestoreProgress(store, get_access_guard()).handle(
                GetRestoreProgressQuery(), ANONYMOUS_ACTOR
            )
