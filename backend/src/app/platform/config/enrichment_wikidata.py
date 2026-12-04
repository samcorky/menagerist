from functools import lru_cache

from app.platform.config.enrichment import EnrichmentProviderSettings


class WikidataSettings(
    EnrichmentProviderSettings, group="enrichment_wikidata", label="Wikidata"
):
    """Wikidata, a free knowledge base: no key is needed, so only the shared switch."""


@lru_cache(maxsize=1)
def get_wikidata_settings() -> WikidataSettings:
    """Return the cached Wikidata settings."""
    return WikidataSettings()
