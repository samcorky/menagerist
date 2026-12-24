from functools import lru_cache
from typing import Annotated

from pydantic import Field

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Tunable
from app.platform.config._types import Cron, Duration, DurationConstraints


class RetentionSettings(
    MenageristBaseSettings, group="retention", label="Deleted items"
):
    """How long deleted content stays recoverable before it is purged."""

    deleted_ttl: Annotated[
        Duration,
        DurationConstraints(ge="1 days", multiple_of="1 days"),
        Field(
            description=(
                "How long deleted content stays recoverable before it is purged, "
                + "written as a time such as 30 days."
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
