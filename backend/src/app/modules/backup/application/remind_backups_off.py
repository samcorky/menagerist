"""Remind an administrator that backups were switched off and forgotten."""

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

from app.modules.backup.domain.backup import PRE_MIGRATION_LABEL
from app.modules.backup.domain.pause import switched_off_warning
from app.shared_kernel.access import Access, System
from app.shared_kernel.cqrs import UseCase

if TYPE_CHECKING:
    from app.modules.backup.ports.backup_store import BackupStore
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(frozen=True, kw_only=True)
class RemindBackupsOffQuery:
    """The time, and when the scheduled backup last succeeded."""

    now: datetime
    last_scheduled: datetime | None


class RemindBackupsOff(UseCase[RemindBackupsOffQuery, str | None]):
    """Judge the stored backups while the schedule is off.

    It reads the files, not the job's runs, because a backup made from the Backups page
    or the command line is not a run. The automatic ones made before an upgrade do not
    count: they say nothing about whether anyone is keeping backups.
    """

    access: ClassVar[Access] = System()

    def __init__(self, store: BackupStore, guard: AccessGuard) -> None:
        self._guard = guard
        self._store = store

    async def _handle(self, request: RemindBackupsOffQuery, actor: Actor) -> str | None:
        kept = [
            summary.created_at
            for summary in await self._store.list()
            if summary.label != PRE_MIGRATION_LABEL
        ]
        return switched_off_warning(
            newest=max(kept, default=None),
            last_scheduled=request.last_scheduled,
            now=request.now,
        )
