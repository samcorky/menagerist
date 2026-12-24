from functools import lru_cache
from pathlib import Path
from typing import Annotated, ClassVar

from pydantic import Field

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Tunable
from app.platform.config._types import ByteLimit, Cron, DataSize, Duration, within


class MediaSettings(MenageristBaseSettings, group="media", label="Media"):
    """Configuration for the media module."""

    retired: ClassVar[dict[str, str]] = {
        "staged_ttl_hours": "staged_ttl",
        "orphaned_ttl_hours": "orphaned_ttl",
    }

    storage_path: Path = Field(
        default=Path("/data/media"),
        description="Directory used to store uploaded media and generated assets.",
    )
    cleanup_schedule: Annotated[
        Cron,
        Field(
            title="Unused uploads clean-up schedule",
            description=(
                "Cron expression for removing expired unattached and unreferenced "
                + "media in the instance timezone. Empty disables the job."
            ),
        ),
        Tunable(),
    ] = "30 * * * *"
    stray_files_schedule: Annotated[
        Cron,
        Field(
            title="Leftover files clean-up schedule",
            description=(
                "Cron expression for removing stored files that no upload refers to, "
                + "in the instance timezone. Empty disables the job."
            ),
        ),
        Tunable(),
    ] = "45 3 * * 0"
    staged_ttl: Annotated[
        Duration,
        within("1 h"),
        Field(
            description=(
                "How long to keep media uploads that have not been attached, written "
                + "as a time such as 24 h. At least 1 h."
            ),
        ),
    ] = "24 h"
    orphaned_ttl: Annotated[
        Duration,
        within("1 h"),
        Field(
            description=(
                "How long to keep media files that are no longer referenced, written "
                + "as a time such as 72 h. At least 1 h."
            ),
        ),
    ] = "72 h"
    min_free_space: Annotated[
        DataSize,
        Field(
            title="Low media space warning",
            description=(
                "Warn on the status page when the disk holding uploaded media has "
                + "less than this free, written as a size such as 2 GiB. "
                + "0 B turns the warning off."
            ),
        ),
        Tunable(),
    ] = "1 GiB"
    max_upload_size: ByteLimit = Field(
        default=100 * 1024 * 1024,
        gt=0,
        description=(
            "Maximum accepted media upload size, written as a size such as 100 MiB. "
            + "A plain number is bytes."
        ),
    )


@lru_cache(maxsize=1)
def get_media_settings() -> MediaSettings:
    """Return the cached media settings."""
    return MediaSettings()
