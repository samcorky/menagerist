from functools import lru_cache
from typing import Annotated

from pydantic import Field

from app.platform.config._markers import Tunable
from app.platform.config.enrichment import EnrichmentProviderSettings


class MusicBrainzSettings(
    EnrichmentProviderSettings, group="enrichment_musicbrainz", label="MusicBrainz"
):
    """MusicBrainz, an open music database: no key is needed, but it is rate limited.

    MusicBrainz asks for no more than one request a second from an application, and
    for a User-Agent that says who is asking, so `MENAGERIST_HTTP_CONTACT` should be set
    before this is turned on. Its data is CC0; cover art comes from the Cover Art
    Archive and can carry its owners' rights.
    """

    lookups_per_second: Annotated[
        int,
        Field(
            title="Lookups a second",
            description=(
                "How many lookups this server makes to MusicBrainz each second, "
                + "across all workers. MusicBrainz allows an application one request "
                + "a second, and each lookup here is one request, so this cannot be "
                + "raised."
            ),
            ge=1,
            le=1,
        ),
        Tunable(),
    ] = 1


@lru_cache(maxsize=1)
def get_musicbrainz_settings() -> MusicBrainzSettings:
    """Return the cached MusicBrainz settings."""
    return MusicBrainzSettings()
