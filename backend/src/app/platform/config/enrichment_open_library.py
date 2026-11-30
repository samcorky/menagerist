from functools import lru_cache

from app.platform.config.enrichment import EnrichmentProviderSettings


class OpenLibrarySettings(
    EnrichmentProviderSettings, group="enrichment_open_library", label="Open Library"
):
    """Open Library, a book source: no key is needed, so only the shared switch."""


@lru_cache(maxsize=1)
def get_open_library_settings() -> OpenLibrarySettings:
    """Return the cached Open Library settings."""
    return OpenLibrarySettings()
