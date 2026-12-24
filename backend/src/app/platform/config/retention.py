from functools import lru_cache
from typing import Annotated, ClassVar

from pydantic import Field

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Tunable
from app.platform.config._types import Cron, Duration, WholeDays, within


class RetentionSettings(
    MenageristBaseSettings, group="retention", label="Deleted items"
):
    """How long deleted content stays recoverable before it is purged."""

    retired: ClassVar[dict[str, str]] = {
        "deleted_days": "deleted_ttl",
    }

    deleted_ttl: Annotated[
        Duration,
        within("1 days"),
        WholeDays,
        Field(
            description=(
                "How long deleted content stays recoverable before it is purged, "
                + "written as a time such as 30 days. At least 1 day."
            ),
        ),
    ] = "30 days"
    purge_schedule: Annotated[
        Cron,
        Field(
            title="Deleted items removal schedule",
            description=(
                "Cron expression for permanently removing content older than the "
                + "retention period, in the instance timezone. Empty, the default, "
                + "leaves it to the data purge-deleted command."
            ),
        ),
        Tunable(),
    ] = ""


@lru_cache(maxsize=1)
def get_retention_settings() -> RetentionSettings:
    """Return the cached retention settings."""
    return RetentionSettings()
