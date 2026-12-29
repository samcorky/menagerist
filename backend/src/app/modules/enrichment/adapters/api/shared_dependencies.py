"""The enrichment dependencies the graph's pictures also need.

Kept apart from `dependencies`, which reaches into other modules' bridges: the graph's
bridge for covers asks for these, and importing them from there would be a cycle.
"""

from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.entrypoints.api.shared.settings_reader import get_settings_reader
from app.modules.enrichment.adapters.persistence.short_lived_source_health_log import (
    ShortLivedSourceHealthLog,
)
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    build_enrichment_repos,
)
from app.modules.enrichment.adapters.platform.reader_provider_settings import (
    ReaderProviderSettings,
)
from app.modules.enrichment.adapters.providers.cached_provider import CachedProvider
from app.modules.enrichment.adapters.providers.digikey_provider import DigiKeyProvider
from app.modules.enrichment.adapters.providers.discogs_provider import DiscogsProvider
from app.modules.enrichment.adapters.providers.igdb_provider import IgdbProvider
from app.modules.enrichment.adapters.providers.musicbrainz_provider import (
    MusicBrainzProvider,
)
from app.modules.enrichment.adapters.providers.open_library_provider import (
    OpenLibraryProvider,
)
from app.modules.enrichment.adapters.providers.tmdb_provider import TmdbProvider
from app.modules.enrichment.adapters.providers.tvmaze_provider import TvmazeProvider
from app.modules.enrichment.adapters.providers.viaf_provider import ViafProvider
from app.modules.enrichment.adapters.providers.wikidata_provider import WikidataProvider
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.ports.provider_settings import ProviderSettings
from app.modules.enrichment.ports.source_health_log import SourceHealthLog
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.platform.app_info import load_app_info
from app.platform.config import (
    get_digikey_settings,
    get_discogs_settings,
    get_igdb_settings,
    get_tmdb_settings,
)
from app.platform.database import get_session_factory
from app.platform.outbound_http import outbound_http
from app.platform.short_lived_store import get_short_lived_store


@lru_cache(maxsize=1)
def get_provider_registry() -> ProviderRegistry:
    """The providers this server has, built once per process.

    Each takes the shared outbound client and stays off until an administrator turns it
    on. Each is wrapped in the cache and the throttle, so no source is asked faster
    than its setting or asked the same thing twice. TMDB, Discogs, IGDB and DigiKey
    need the owner's own credentials from the deployment settings, and say so when a
    lookup is asked for without them.
    MusicBrainz is held to one request a second, so each of its lookups is one request.
    """
    store = get_short_lived_store()
    settings = get_provider_settings()
    http = outbound_http()
    token = get_tmdb_settings().read_token
    discogs = get_discogs_settings().personal_access_token
    igdb = get_igdb_settings()
    digikey = get_digikey_settings()
    twitch_id, secret = igdb.client_id, igdb.client_secret
    health = get_source_health_log()
    version = load_app_info().version
    return ProviderRegistry(
        [
            CachedProvider(
                OpenLibraryProvider(http), store, settings, health, version=version
            ),
            CachedProvider(
                WikidataProvider(http), store, settings, health, version=version
            ),
            CachedProvider(
                MusicBrainzProvider(http), store, settings, health, version=version
            ),
            CachedProvider(
                ViafProvider(http), store, settings, health, version=version
            ),
            CachedProvider(
                TmdbProvider(http, token.get_secret_value() if token else None),
                store,
                settings,
                health,
                version=version,
            ),
            CachedProvider(
                DiscogsProvider(http, discogs.get_secret_value() if discogs else None),
                store,
                settings,
                health,
                version=version,
            ),
            CachedProvider(
                TvmazeProvider(http), store, settings, health, version=version
            ),
            CachedProvider(
                IgdbProvider(
                    http,
                    twitch_id.get_secret_value() if twitch_id else None,
                    secret.get_secret_value() if secret else None,
                ),
                store,
                settings,
                health,
                version=version,
            ),
            CachedProvider(
                DigiKeyProvider(
                    http,
                    _revealed(digikey.client_id),
                    _revealed(digikey.client_secret),
                    site=digikey.site,
                    language=digikey.language,
                ),
                store,
                settings,
                health,
                version=version,
            ),
        ]
    )


def _revealed(secret: SecretStr | None) -> str | None:
    return secret.get_secret_value() if secret else None


def get_source_health_log() -> SourceHealthLog:
    """The record of how each source has been answering, in the shared store."""
    return ShortLivedSourceHealthLog(get_short_lived_store())


def get_provider_settings() -> ProviderSettings:
    """Which providers the administrator turned on, read from the instance settings."""
    return ReaderProviderSettings(get_settings_reader)


async def get_enrichment_repos(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> AsyncIterator[EnrichmentRepos]:
    """Return a read-only repository bundle over the enrichment tables."""
    async with session_factory() as session:
        yield build_enrichment_repos(session)
