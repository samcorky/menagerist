from functools import lru_cache
from typing import Annotated

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.settings_reader import get_settings_reader
from app.modules.enrichment.adapters.platform.reader_provider_settings import (
    ReaderProviderSettings,
)
from app.modules.enrichment.adapters.providers.open_library_provider import (
    OpenLibraryProvider,
)
from app.modules.enrichment.application.list_enrichment_providers import (
    ListEnrichmentProviders,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.ports.provider_settings import ProviderSettings
from app.platform.outbound_http import outbound_http
from app.shared_kernel.access_guard import AccessGuard


@lru_cache(maxsize=1)
def get_provider_registry() -> ProviderRegistry:
    """The providers this server has, built once per process.

    Each takes the shared outbound client and stays off until an administrator turns it
    on. TMDB and MusicBrainz are added here by their own issues.
    """
    return ProviderRegistry([OpenLibraryProvider(outbound_http())])


def get_provider_settings() -> ProviderSettings:
    """Which providers the administrator turned on, read from the instance settings."""
    return ReaderProviderSettings(get_settings_reader())


def get_list_enrichment_providers_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    settings: Annotated[ProviderSettings, Depends(get_provider_settings)],
) -> ListEnrichmentProviders:
    return ListEnrichmentProviders(guard, registry, settings)
