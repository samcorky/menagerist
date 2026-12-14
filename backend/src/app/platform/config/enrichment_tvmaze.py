from functools import lru_cache
from typing import Annotated

from pydantic import Field

from app.platform.config._markers import Tunable
from app.platform.config.enrichment import EnrichmentProviderSettings


class TvmazeSettings(
    EnrichmentProviderSettings, group="enrichment_tvmaze", label="TVmaze"
):
    """TVmaze, a database of television that needs no key.

    Its data is licensed CC BY-SA 4.0: it is credited where it shows, and what is saved
    from it keeps that licence.
    """

    enabled: Annotated[
        bool,
        Field(
            title="Turned on",
            description=(
                "Whether TVmaze may be searched to fill in an item. It is off until "
                + "turned on. Its data is licensed CC BY-SA 4.0, which applies to "
                + "what you save from it."
            ),
        ),
        Tunable(),
    ] = False
    lookups_per_second: Annotated[
        int,
        Field(
            title="Lookups a second",
            description=(
                "How many lookups this server makes to TVmaze each second, across "
                + "all workers. TVmaze allows 20 requests every 10 seconds and a "
                + "lookup can be two, so this cannot be raised."
            ),
            ge=1,
            le=1,
        ),
        Tunable(),
    ] = 1


@lru_cache(maxsize=1)
def get_tvmaze_settings() -> TvmazeSettings:
    """Return the cached TVmaze settings."""
    return TvmazeSettings()
