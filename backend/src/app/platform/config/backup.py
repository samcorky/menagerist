from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Tunable
from app.platform.config._types import (
    ByteLimit,
    Cron,
    DataSize,
    Duration,
    DurationConstraints,
)


class BackupSettings(MenageristBaseSettings, group="backup", label="Backups"):
    """Instance backup storage, retention and upload limits."""

    path: Path = Field(
        default=Path("/data/backups"),
        description="Directory used to store instance backup archives.",
    )
    staging_path: Path | None = Field(
        default=None,
        description=(
            "Directory for the temporary copies a restore or upload makes, such as "
            + "the original files it can put back if the restore fails. Unset keeps "
            + "them in a .staging folder inside the backup directory. Set it when "
            + "the backup directory is read-only or short of space; it needs room "
            + "for your media and must be writable by the app. Menagerist keeps "
            + "its files in a backup-staging folder inside it."
        ),
    )
    user_export_ttl: Annotated[
        Duration,
        DurationConstraints(ge="1 h", le="3650 days"),
        Field(
            title="Data export lifetime",
            description=(
                "How long to keep a person's downloadable data export, written as a "
                + "time such as 24 h or 2 days."
            ),
        ),
        Tunable(),
    ] = "24 h"
    before_migrate: bool = Field(
        default=True,
        description=(
            "Create a backup before applying database migrations. Enabled by default."
        ),
    )
    keep_last: Annotated[
        int,
        Field(
            ge=1,
            title="Backups to keep",
            description="Minimum number of ordinary backups to retain.",
        ),
        Tunable(),
    ] = 7
    pre_migration_keep: int = Field(
        default=3,
        ge=1,
        description="Minimum number of pre-migration backups to retain.",
    )
    schedule: Annotated[
        Cron,
        Field(
            title="Backup schedule",
            description=(
                "Cron expression for scheduled backups in the instance timezone. "
                + "Empty disables scheduled backups; "
                + "each success is followed by retention."
            ),
        ),
        Tunable(),
    ] = "0 3 * * *"
    prune_exports_schedule: Annotated[
        Cron,
        Field(
            title="Export clean-up schedule",
            description=(
                "Cron expression for expiring downloadable data exports. "
                + "Empty disables the job."
            ),
        ),
        Tunable(),
    ] = "0 * * * *"
    min_free_space: Annotated[
        DataSize,
        Field(
            title="Low backup space warning",
            description=(
                "Warn on the status page when the disk holding backups has less than "
                + "this free, written as a size such as 10 GiB. 0 B turns the "
                + "warning off."
            ),
        ),
        Tunable(),
    ] = "1 GiB"
    max_upload_size: ByteLimit = Field(
        default=8 * 1024 * 1024 * 1024,
        gt=0,
        description=(
            "Maximum accepted backup archive upload size, written as a size such "
            + "as 8 GiB. A plain number is bytes."
        ),
    )


@lru_cache(maxsize=1)
def get_backup_settings() -> BackupSettings:
    """Return the cached backup settings."""
    return BackupSettings()
