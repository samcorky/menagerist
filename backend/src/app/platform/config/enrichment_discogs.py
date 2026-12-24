from functools import lru_cache
from typing import Annotated

from pydantic import Field, SecretStr

from app.platform.config._markers import Tunable
from app.platform.config._types import Duration, DurationConstraints
from app.platform.config.enrichment import EnrichmentProviderSettings


class DiscogsSettings(
    EnrichmentProviderSettings, group="enrichment_discogs", label="Discogs"
):
    """Discogs, a database of records and CDs that needs a personal access token.

    The token is generated in the owner's own Discogs account (Settings, Developers),
    given as `MENAGERIST_ENRICHMENT_DISCOGS_PERSONAL_ACCESS_TOKEN` or, preferably, a
    `menagerist_enrichment_discogs_personal_access_token` file in the secrets
    directory. Without it the source cannot be searched, even when turned on. Discogs'
    terms ban charging for what it gives free, and allow nothing shown to be more than
    six hours old. Its pictures are restricted data: shown live, never kept.
    """

    enabled: Annotated[
        bool,
        Field(
            title="Turned on",
            description=(
                "Whether Discogs may be searched to fill in an item. It is off until "
                + "turned on, and needs the access token set first. Discogs' API "
                + "terms apply to what you do with what it returns."
            ),
        ),
        Tunable(),
    ] = False
    cache_ttl: Annotated[
        Duration,
        DurationConstraints(ge="0 h", le="6 h"),
        Field(
            title="Keep lookups for",
            description=(
                "How long a search or a fetched record is remembered, so the same "
                + "lookup does not contact Discogs again, written as a time such as "
                + "6 h. Its terms allow six hours at most. 0 h turns the cache off."
            ),
        ),
        Tunable(),
    ] = "6 h"
    lookups_per_second: Annotated[
        int,
        Field(
            title="Lookups a second",
            description=(
                "How many lookups this server makes to Discogs each second, across "
                + "all workers. Discogs allows 60 requests a minute with a token, so "
                + "this cannot be raised."
            ),
            ge=1,
            le=1,
        ),
        Tunable(),
    ] = 1
    personal_access_token: SecretStr | None = Field(
        default=None,
        min_length=1,
        description=(
            "A personal access token from your own Discogs account. It is sent to "
            + "Discogs with each lookup and never shown, so prefer its Docker secret "
            + "file."
        ),
    )


@lru_cache(maxsize=1)
def get_discogs_settings() -> DiscogsSettings:
    """Return the cached Discogs settings."""
    return DiscogsSettings()
