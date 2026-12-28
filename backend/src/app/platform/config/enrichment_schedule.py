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
                + "in it and lists that on the Sources page. It fills in nothing, "
                + "except for a person who has asked it to fill in empty fields. "
                + "It also looks for gaps in what you have of a collection, director "
                + "or author, and for people you have that an item is not connected "
                + "to, and lists those apart. "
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
                "Let the scheduled check link your items, look at them against "
                + "their sources and look for gaps and connections. Turn it off to "
                + "be left out of it; checking by hand still works."
            ),
        ),
        Tunable(scope=Scope.USER),
    ] = True
    scheduled_fill: Annotated[
        bool,
        Field(
            title="Fill in empty fields on the scheduled check",
            description=(
                "Let the scheduled check fill in the empty fields of your linked items "
                + "by itself, as Enrich does, instead of listing them for you. A value "
                + "that differs from one an item already has still waits for you, and "
                + "each night's writes are one run you can undo."
            ),
        ),
        Tunable(scope=Scope.USER),
    ] = False
    sources_panel: Annotated[
        bool,
        Field(
            title="Show what your sources say on an item",
            description=(
                "Show From your sources on an item's page: what each linked source "
                + "said when it was last read, with a button to add it. It asks no "
                + "source as the page opens. An item type can turn it off for its "
                + "items."
            ),
        ),
        Tunable(scope=Scope.USER),
    ] = True


@lru_cache(maxsize=1)
def get_enrichment_schedule_settings() -> EnrichmentScheduleSettings:
    """Return the cached settings for the scheduled check."""
    return EnrichmentScheduleSettings()
