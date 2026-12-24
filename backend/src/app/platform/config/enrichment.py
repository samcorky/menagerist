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
from app.platform.config._types import Duration, DurationConstraints

PROVIDER_GROUP_PREFIX = "enrichment_"


class EnrichmentProviderSettings(MenageristBaseSettings, section="Enrichment sources"):
    """Base of a provider's settings: whether it is on, and how it is used."""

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
    cache_ttl: Annotated[
        Duration,
        DurationConstraints(ge="0 h", le="30 days"),
        Field(
            title="Keep lookups for",
            description=(
                "How long a search or a fetched record is remembered, so the same "
                + "lookup does not contact the source again, written as a time such "
                + "as 24 h. 0 h turns the cache off."
            ),
        ),
        Tunable(),
    ] = "24 h"
    forget_on_upgrade: Annotated[
        bool,
        Field(
            title="Forget lookups after an upgrade",
            description=(
                "Ask the source again once this Menagerist has been upgraded, rather "
                + "than use what an earlier version remembered, which may lack "
                + "something the new one reads."
            ),
        ),
        Tunable(),
    ] = True
    lookups_per_second: Annotated[
        int,
        Field(
            title="Lookups a second",
            description=(
                "How many lookups this server makes to the source each second, "
                + "across all workers. A lookup can be up to three requests, so "
                + "leave this at the source's published limit or below."
            ),
            ge=1,
            le=20,
        ),
        Tunable(),
    ] = 1
