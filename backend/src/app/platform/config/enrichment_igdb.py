from functools import lru_cache
from typing import Annotated

from pydantic import Field, SecretStr

from app.platform.config._markers import Tunable
from app.platform.config.enrichment import EnrichmentProviderSettings


class IgdbSettings(EnrichmentProviderSettings, group="enrichment_igdb", label="IGDB"):
    """IGDB, a database of video games, which needs a Twitch application.

    Register an application at dev.twitch.tv and give its client ID and client secret
    as `MENAGERIST_ENRICHMENT_IGDB_CLIENT_ID` and `..._CLIENT_SECRET` (the secret
    preferably as a `menagerist_enrichment_igdb_client_secret` file in the secrets
    directory). The server gets its own access token from Twitch with them and renews
    it; there is no sign-in screen. Without both the source cannot be searched, even
    when turned on.
    """

    enabled: Annotated[
        bool,
        Field(
            title="Turned on",
            description=(
                "Whether IGDB may be searched to fill in an item. It is off until "
                + "turned on, and needs the client ID and secret set first. Twitch's "
                + "developer terms apply to what you do with what it returns."
            ),
        ),
        Tunable(),
    ] = False
    lookups_per_second: Annotated[
        int,
        Field(
            title="Lookups a second",
            description=(
                "How many lookups this server makes to IGDB each second, across all "
                + "workers. IGDB allows four requests a second."
            ),
            ge=1,
            le=4,
        ),
        Tunable(),
    ] = 4
    client_id: SecretStr | None = Field(
        default=None,
        min_length=1,
        description=(
            "The client ID of your Twitch application. It is sent only to Twitch "
            + "and IGDB, and kept out of logs."
        ),
    )
    client_secret: SecretStr | None = Field(
        default=None,
        min_length=1,
        description=(
            "The client secret of your Twitch application. It is sent only to Twitch "
            + "and never shown, so prefer its Docker secret file."
        ),
    )


@lru_cache(maxsize=1)
def get_igdb_settings() -> IgdbSettings:
    """Return the cached IGDB settings."""
    return IgdbSettings()
