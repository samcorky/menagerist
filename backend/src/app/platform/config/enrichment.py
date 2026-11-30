"""What every outside enrichment source has in its settings.

A provider gets its own settings group, `enrichment_<key>`, so its variables read
`MENAGERIST_ENRICHMENT_<KEY>_<FIELD>`: a subclass of `EnrichmentProviderSettings` adds
what that source needs (an API key as a deployment-only secret, a rate limit) next to
the shared `enabled` switch.
"""

from typing import Annotated

from pydantic import Field

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Tunable

PROVIDER_GROUP_PREFIX = "enrichment_"


class EnrichmentProviderSettings(MenageristBaseSettings):
    """Base of a provider's settings: whether an administrator turned it on."""

    enabled: Annotated[
        bool,
        Field(
            title="Turned on",
            description=(
                "Whether this source may be searched to fill in an item. It is off "
                + "until turned on, and nothing contacts the source while it is off."
            ),
        ),
        Tunable(),
    ] = False
