"""Scheduled backup jobs, composed from the backup use cases."""

from datetime import timedelta
from typing import TYPE_CHECKING

from app.entrypoints.api.shared.settings_reader import get_settings_reader
from app.modules.backup.adapters.user_export_ttl import user_export_ttl
from app.modules.backup.application.setting_keys import KEEP_LAST
from app.modules.backup.domain.pause import switched_off_warning
from app.platform.config.backup import get_backup_settings
from app.platform.config.media import get_media_settings
from app.shared_kernel.jobs import (
    HealthRule,
    JobContribution,
    JobDefinition,
    Lane,
    MissedRun,
    job,
)
from app.shared_kernel.progress import NULL_PROGRESS

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.jobs import JobSituation
    from app.shared_kernel.progress import ProgressReporter


def backup_schedules() -> dict[str, str]:
    """Expose deployment schedules to the settings-backed schedule source."""
    settings = get_backup_settings()
    return {
        "backup.schedule": settings.schedule,
        "backup.prune_exports_schedule": settings.prune_exports_schedule,
    }


async def create_scheduled_backup(
    actor: Actor, progress: ProgressReporter = NULL_PROGRESS
) -> object:
    """Back up the shared volumes, refusing to archive a worker that lacks them."""
    from app.entrypoints.api.shared.backup_operations import create_backup

    media_path = get_media_settings().storage_path
    if not media_path.is_dir():
        raise FileNotFoundError(
            f"The media directory {media_path} is missing; "
            + "mount the API's data volumes on the worker."
        )
    return await create_backup(label="scheduled", actor=actor, progress=progress)


async def prune_scheduled_backups(actor: Actor) -> object:
    """Apply the configured retention after a successful scheduled backup."""
    from app.entrypoints.api.shared.access_guard import get_access_guard
    from app.modules.backup.adapters.storage.instance_storage import instance_store
    from app.modules.backup.application.prune_backups import (
        PruneBackups,
        PruneBackupsCommand,
    )

    settings = get_backup_settings()
    reader = get_settings_reader()
    return await PruneBackups(
        instance_store(settings),
        get_access_guard(),
        keep_last=await reader.get(KEEP_LAST),
        pre_migration_keep=settings.pre_migration_keep,
        user_export_ttl=await user_export_ttl(reader),
    ).handle(PruneBackupsCommand(), actor)


@job(
    JobDefinition(
        job_key="backup.prune_exports",
        schedule_key="backup.prune_exports_schedule",
        title="Clear expired exports",
        description="Removes personal exports once they have expired.",
    )
)
async def prune_expired_exports(
    actor: Actor, progress: ProgressReporter = NULL_PROGRESS
) -> None:
    """Expire user exports without applying backup retention."""
    from app.entrypoints.api.shared.access_guard import get_access_guard
    from app.modules.backup.adapters.storage.instance_storage import instance_store
    from app.modules.backup.application.prune_user_exports import (
        PruneUserExports,
        PruneUserExportsCommand,
    )

    await PruneUserExports(
        instance_store(get_backup_settings()),
        get_access_guard(),
        user_export_ttl=await user_export_ttl(get_settings_reader()),
    ).handle(PruneUserExportsCommand(), actor)


async def remind_when_switched_off(situation: JobSituation) -> str | None:
    """Warn when backups were turned off and forgotten.

    It reads the backup files, not the job's runs, because a backup made from the
    Backups page or the command line is not a run.
    """
    from app.entrypoints.api.shared.access_guard import get_access_guard
    from app.modules.backup.adapters.storage.instance_storage import instance_store
    from app.modules.backup.application.list_backups import (
        ListBackups,
        ListBackupsQuery,
    )
    from app.shared_kernel.actor import SYSTEM_ACTOR

    if situation.schedule is not None:
        return None
    page = await ListBackups(
        instance_store(get_backup_settings()), get_access_guard()
    ).handle(ListBackupsQuery(limit=1), SYSTEM_ACTOR)
    newest = page.items[0].created_at if page.items else None
    return switched_off_warning(newest=newest, now=situation.now)


@job(
    JobDefinition(
        job_key="backup.create",
        lane=Lane.HEAVY,
        missed_run=MissedRun.RUN_ONCE,
        max_lateness=timedelta(hours=12),
        stale_after_intervals=2,
        fail_on=frozenset({HealthRule.STALE}),
        advice=(remind_when_switched_off,),
        schedule_key="backup.schedule",
        title="Back up everything",
        description="Saves a full copy of your collection, keeping the newest.",
    )
)
async def create_then_prune_backups(
    actor: Actor, progress: ProgressReporter = NULL_PROGRESS
) -> None:
    """Back up, then apply retention; a failed backup prunes nothing."""
    await create_scheduled_backup(actor, progress)
    await prune_scheduled_backups(actor)


def backup_job_contribution() -> JobContribution:
    """The backup module's jobs and their deployment schedules."""
    return JobContribution.from_handlers(
        create_then_prune_backups, prune_expired_exports, schedules=backup_schedules
    )
