from functools import lru_cache
from typing import Annotated

from pydantic import Field, SecretStr

from app.platform.config._markers import Tunable
from app.platform.config.enrichment import EnrichmentProviderSettings


class DigiKeySettings(
    EnrichmentProviderSettings, group="enrichment_digikey", label="DigiKey"
):
    """DigiKey, an electronic parts distributor, which needs a DigiKey application.

    Create an application at developer.digikey.com subscribed to Product Information
    V4, and give its client ID and client secret as
    `MENAGERIST_ENRICHMENT_DIGIKEY_CLIENT_ID` and `..._CLIENT_SECRET` (the secret
    preferably as a `menagerist_enrichment_digikey_client_secret` file in the secrets
    directory), and DigiKey's country site and language as `..._SITE` and
    `..._LANGUAGE`. The server gets its own access token with them and renews it;
    there is no sign-in screen. Without the ID and secret the source cannot be
    searched, even when turned on.
    """

    enabled: Annotated[
        bool,
        Field(
            title="Turned on",
            description=(
                "Whether DigiKey may be searched to fill in a part. It is off until "
                + "turned on, and needs the client ID and secret set first. DigiKey's "
                + "API terms apply to what you do with what it returns: they cover a "
                + "public website or a tool for buying from DigiKey, and forbid "
                + "building your own database from it."
            ),
        ),
        Tunable(),
    ] = False
    lookups_per_second: Annotated[
        int,
        Field(
            title="Lookups a second",
            description=(
                "How many lookups this server makes to DigiKey each second, across "
                + "all workers. DigiKey allows 120 requests a minute and 1,000 a "
                + "day, and once a reply says either is used up the source is left "
                + "alone until it renews."
            ),
            ge=1,
            le=2,
        ),
        Tunable(),
    ] = 1
    site: Annotated[
        str,
        Field(
            title="DigiKey site",
            description=(
                "Which of DigiKey's country sites answers, as its two-letter code "
                + "(US, UK, DE and so on). It sets the product links and which "
                + "parts show."
            ),
            pattern=r"^[A-Z]{2}$",
        ),
    ] = "US"
    language: Annotated[
        str,
        Field(
            title="Language",
            description=(
                "The language DigiKey describes parts in, as its two-letter code "
                + "(en, de, fr and so on), where the site offers it."
            ),
            pattern=r"^[a-z]{2}$",
        ),
    ] = "en"
    client_id: SecretStr | None = Field(
        default=None,
        min_length=1,
        description=(
            "The client ID of your DigiKey application. It is sent only to DigiKey, "
            + "and kept out of logs."
        ),
    )
    client_secret: SecretStr | None = Field(
        default=None,
        min_length=1,
        description=(
            "The client secret of your DigiKey application. It is sent only to "
            + "DigiKey and never shown, so prefer its Docker secret file."
        ),
    )


@lru_cache(maxsize=1)
def get_digikey_settings() -> DigiKeySettings:
    """Return the cached DigiKey settings."""
    return DigiKeySettings()
