"""When the sources are checked for what has changed, without anyone asking."""

from functools import lru_cache
from typing import Annotated

from pydantic import Field

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Scope, Tunable
from app.platform.config._types import Cron  # noqa: TC001 - pydantic resolves it at runtime


class EnrichmentScheduleSettings(
    MenageristBaseSettings, group="enrichment", label="Checking sources"
):
    """The scheduled check of items against their sources."""

    schedule: Annotated[
        Cron,
        Field(
            title="Check items against their sources",
            description=(
                "Cron expression, in the instance timezone, for checking each person's "
                + "items against their sources. A check links an item wherever a "
                + "shared id leaves no doubt, then reads what the sources would put "
                + "in it and lists that on the Sources page; it fills in nothing. "
                + "Items checked in the last six days are left for a later check. "
                + "Empty turns it off."
            ),
        ),
        Tunable(),
    ] = ""
    scheduled_check: Annotated[
        bool,
        Field(
            title="Check my items",
            description=(
                "Let the scheduled check link your items and look at them against "
                + "their sources. Turn it off to be left out of it; checking by hand "
                + "still works."
            ),
        ),
        Tunable(scope=Scope.USER),
    ] = True
    waiting_seen_at: Annotated[
        str,
        Field(
            max_length=40,
            title="Waiting for you, last opened",
            description=(
                "When the page listing what the runs left for you was last opened, "
                + "as an ISO date and time. The count beside Sources counts only "
                + "what came after it. Set by opening that page."
            ),
        ),
        Tunable(scope=Scope.USER, hidden=True, env_default=False),
    ] = ""


@lru_cache(maxsize=1)
def get_enrichment_schedule_settings() -> EnrichmentScheduleSettings:
    """Return the cached settings for the scheduled check."""
    return EnrichmentScheduleSettings()
