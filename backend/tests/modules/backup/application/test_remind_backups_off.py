"""Backups that were switched off and forgotten are mentioned once a month old."""

from datetime import UTC, datetime, timedelta
from uuid import uuid7

import pytest

from app.modules.backup.adapters.storage.in_memory_backup_store import (
    InMemoryBackupStore,
)
from app.modules.backup.application.remind_backups_off import (
    RemindBackupsOff,
    RemindBackupsOffQuery,
)
from app.modules.backup.domain.backup import BackupSummary
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR

NOW = datetime(2026, 12, 25, 12, tzinfo=UTC)
LONG_AGO = NOW - timedelta(days=200)


@pytest.mark.parametrize(
    ("backups", "last_scheduled", "expected"),
    [
        (
            [("manual", 45), ("scheduled", 80)],
            LONG_AGO,
            "Backups are switched off, and the last one was 45 days ago.",
        ),
        ([("manual", 30)], LONG_AGO, None),
        # Never backed up here, so perhaps backed up some other way.
        ([], None, None),
        ([("pre-migration", 45)], None, None),
        # An upgrade's own backup does not stand in for one somebody keeps.
        (
            [("pre-migration", 1), ("manual", 45)],
            None,
            "Backups are switched off, and the last one was 45 days ago.",
        ),
        (
            [],
            LONG_AGO,
            "Backups are switched off, and none of the earlier ones can be found.",
        ),
    ],
)
async def test_what_is_said_about_the_stored_backups(
    backups: list[tuple[str, int]],
    last_scheduled: datetime | None,
    expected: str | None,
) -> None:
    """Each case is the backups kept, as label and age in days."""
    store = InMemoryBackupStore()
    for label, days in backups:
        summary = BackupSummary(
            id=uuid7(),
            label=label,
            size=1,
            created_at=NOW - timedelta(days=days),
            alembic_revision="head",
            app_version="1",
        )
        store.summaries[summary.id] = summary

    said = await RemindBackupsOff(store, InMemoryAccessGuard()).handle(
        RemindBackupsOffQuery(now=NOW, last_scheduled=last_scheduled), SYSTEM_ACTOR
    )

    assert said == expected
