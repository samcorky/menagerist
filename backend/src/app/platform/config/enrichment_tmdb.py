from functools import lru_cache
from typing import Annotated

from pydantic import Field, SecretStr

from app.platform.config._markers import Tunable
from app.platform.config.enrichment import EnrichmentProviderSettings


class TmdbSettings(EnrichmentProviderSettings, group="enrichment_tmdb", label="TMDB"):
    """TMDB, a film, TV and people source that needs its own access token.

    TMDB is free for personal, non-commercial use only; commercial use needs its
    written agreement. The access token is the "API Read Access Token" of the owner's
    own TMDB account (Settings, API), given as `MENAGERIST_ENRICHMENT_TMDB_READ_TOKEN`
    or, preferably, a `menagerist_enrichment_tmdb_read_token` file in the secrets
    directory. Without it the source cannot be searched, even when turned on.
    """

    enabled: Annotated[
        bool,
        Field(
            title="Turned on",
            description=(
                "Whether TMDB may be searched to fill in an item. It is off until "
                + "turned on, and needs the access token set first. TMDB's terms allow "
                + "personal, non-commercial use only; do not turn this on for a "
                + "service that is sold or run for profit."
            ),
        ),
        Tunable(),
    ] = False
    lookups_per_second: Annotated[
        int,
        Field(
            title="Lookups a second",
            description=(
                "How many lookups this server makes to TMDB each second, across all "
                + "workers. TMDB publishes no fixed limit but treats heavy use as a "
                + "breach of its terms, so keep this low."
            ),
            ge=1,
            le=20,
        ),
        Tunable(),
    ] = 4
    read_token: SecretStr | None = Field(
        default=None,
        min_length=1,
        description=(
            "The API Read Access Token from your own TMDB account. It is sent to "
            + "TMDB with each lookup and never shown, so prefer its Docker secret file."
        ),
    )


@lru_cache(maxsize=1)
def get_tmdb_settings() -> TmdbSettings:
    """Return the cached TMDB settings."""
    return TmdbSettings()
