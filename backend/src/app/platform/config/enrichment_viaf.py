from functools import lru_cache

from app.platform.config.enrichment import EnrichmentProviderSettings


class ViafSettings(EnrichmentProviderSettings, group="enrichment_viaf", label="VIAF"):
    """VIAF, a name authority source: no key is needed, so only the shared switch."""


@lru_cache(maxsize=1)
def get_viaf_settings() -> ViafSettings:
    """Return the cached VIAF settings."""
    return ViafSettings()
