from collections.abc import AsyncIterator
from functools import lru_cache
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.enrichment_queue_check import (
    EnrichmentQueueCheck,
)
from app.entrypoints.api.shared.bridges.enrichment_sources_check import (
    EnrichmentSourcesCheck,
)
from app.entrypoints.api.shared.bridges.scheduler_jobs_check import SchedulerJobsCheck
from app.entrypoints.api.shared.bridges.scheduler_worker_check import (
    SchedulerWorkerCheck,
)
from app.entrypoints.api.shared.bridges.sign_in_protection_check import (
    SignInProtectionCheck,
)
from app.entrypoints.api.shared.settings_reader import get_settings_reader
from app.modules.system.adapters.persistence.unit_of_work import create_system_uow
from app.modules.system.adapters.persistence.update_check_store import (
    SqlAlchemyUpdateCheckStore,
)
from app.modules.system.adapters.platform.app_info_adapter import PackageAppInfoAdapter
from app.modules.system.adapters.platform.cached_geocoder import CachedGeocoder
from app.modules.system.adapters.platform.checks.cors_configuration_check import (
    CorsConfigurationCheck,
)
from app.modules.system.adapters.platform.checks.database_connectivity_check import (
    DatabaseConnectivityCheck,
)
from app.modules.system.adapters.platform.checks.database_migration_check import (
    DatabaseMigrationCheck,
)
from app.modules.system.adapters.platform.checks.database_pool_utilization_check import (  # noqa: E501
    DatabasePoolUtilizationCheck,
)
from app.modules.system.adapters.platform.checks.outbound_proxy_check import (
    OutboundProxyCheck,
)
from app.modules.system.adapters.platform.checks.proxy_configuration_check import (
    ProxyConfigurationCheck,
)
from app.modules.system.adapters.platform.checks.storage_check import StorageCheck
from app.modules.system.adapters.platform.photon_geocoder import PhotonGeocoder
from app.modules.system.adapters.platform.readiness_check_registry import (
    ReadinessCheckRegistry,
)
from app.modules.system.adapters.scheduling.jobs import image_provider, release_provider
from app.modules.system.application.check_for_updates import CheckForUpdates
from app.modules.system.application.describe_place import DescribePlace
from app.modules.system.application.get_about import GetAbout
from app.modules.system.application.get_health import GetHealth
from app.modules.system.application.get_health_ready import GetHealthReady
from app.modules.system.application.get_health_ready_detail import GetHealthReadyDetail
from app.modules.system.application.get_map_tiles import GetMapTiles
from app.modules.system.application.get_version import GetVersion
from app.modules.system.application.get_version_detail import (
    GetVersionDetail,
    VersionDetailSources,
)
from app.modules.system.application.get_web_app_manifest import GetWebAppManifest
from app.modules.system.application.look_up_places import LookUpPlaces
from app.modules.system.application.run_browser_check import RunBrowserCheck
from app.modules.system.application.setting_keys import (
    ADDRESS_LOOKUP_ENABLED,
    ADDRESS_LOOKUP_URL,
    BRANDING_DESCRIPTION,
    BRANDING_NAME,
    BRANDING_SHORT_NAME,
    MAP_TILE_ATTRIBUTION,
    MAP_TILE_MAX_ZOOM,
    MAP_TILE_URL,
    RELEASE_CHANNEL,
)
from app.modules.system.domain.branding import Branding
from app.modules.system.domain.map_tiles import MapTiles
from app.modules.system.domain.release import ReleaseChannel
from app.modules.system.ports.geocoder import Geocoder
from app.platform.app_info import load_app_info
from app.platform.config.api import get_api_settings
from app.platform.config.backup import get_backup_settings
from app.platform.config.media import get_media_settings
from app.platform.config.outbound_http import get_outbound_http_settings
from app.platform.config.release import get_release_settings
from app.platform.database import get_session_factory
from app.platform.outbound_http import outbound_http
from app.platform.short_lived_store import get_short_lived_store
from app.platform.storage_probe import storage_directories

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.shared_kernel.access_guard import AccessGuard


def get_get_health_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetHealth:
    return GetHealth(guard)


@lru_cache(maxsize=1)
def get_storage_check() -> StorageCheck:
    """Return the process-wide storage check and its cached probe results."""
    return StorageCheck(
        storage_directories(get_media_settings(), get_backup_settings())
    )


def _readiness_registry(
    session_factory: async_sessionmaker[AsyncSession],
) -> ReadinessCheckRegistry:
    outbound = get_outbound_http_settings()
    return ReadinessCheckRegistry(
        [
            DatabaseConnectivityCheck(session_factory),
            DatabaseMigrationCheck(session_factory),
            DatabasePoolUtilizationCheck(),
            ProxyConfigurationCheck(),
            CorsConfigurationCheck(get_api_settings().cors_origins),
            OutboundProxyCheck(
                http_proxy=outbound.http_proxy,
                https_proxy=outbound.https_proxy,
                no_proxy=outbound.no_proxy,
            ),
            get_storage_check(),
            SchedulerWorkerCheck(session_factory),
            SchedulerJobsCheck(session_factory),
            SignInProtectionCheck(session_factory),
            EnrichmentSourcesCheck(),
            EnrichmentQueueCheck(),
        ]
    )


def get_get_health_ready_use_case(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetHealthReady:
    return GetHealthReady(_readiness_registry(session_factory), guard)


def get_get_health_ready_detail_use_case(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetHealthReadyDetail:
    return GetHealthReadyDetail(_readiness_registry(session_factory), guard)


def get_get_about_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetAbout:
    return GetAbout(PackageAppInfoAdapter(), guard)


def get_get_version_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetVersion:
    return GetVersion(PackageAppInfoAdapter(), guard)


async def get_branding() -> Branding:
    """The instance's branding as the deployment or an administrator set it.

    An empty description falls back to the package description, which the API's
    OpenAPI summary also shows.
    """
    reader = get_settings_reader()
    description = await reader.get(BRANDING_DESCRIPTION)
    return Branding(
        name=await reader.get(BRANDING_NAME),
        short_name=await reader.get(BRANDING_SHORT_NAME),
        description=description or load_app_info().project.description or "",
    )


async def get_map_tiles() -> MapTiles | None:
    """The tile source maps are drawn from, or None while no address is set."""
    reader = get_settings_reader()
    url = await reader.get(MAP_TILE_URL)
    if not url:
        return None
    return MapTiles(
        url=url,
        attribution=await reader.get(MAP_TILE_ATTRIBUTION),
        max_zoom=await reader.get(MAP_TILE_MAX_ZOOM),
    )


def get_get_map_tiles_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    tiles: Annotated[MapTiles | None, Depends(get_map_tiles)],
) -> GetMapTiles:
    return GetMapTiles(guard, tiles=tiles)


@lru_cache(maxsize=4)
def _geocoder_for(url: str) -> Geocoder:
    """One per service, so its throttle and fallback are shared by every request."""
    return CachedGeocoder(
        PhotonGeocoder(outbound_http(), url), get_short_lived_store(), source=url
    )


async def get_geocoder() -> Geocoder | None:
    """The address lookup service, or None until an administrator turns it on."""
    settings = get_settings_reader()
    if not await settings.get(ADDRESS_LOOKUP_ENABLED):
        return None
    return _geocoder_for(await settings.get(ADDRESS_LOOKUP_URL))


def get_look_up_places_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    geocoder: Annotated[Geocoder | None, Depends(get_geocoder)],
) -> LookUpPlaces:
    return LookUpPlaces(guard, geocoder=geocoder)


def get_describe_place_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    geocoder: Annotated[Geocoder | None, Depends(get_geocoder)],
) -> DescribePlace:
    return DescribePlace(guard, geocoder=geocoder)


def get_get_web_app_manifest_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    branding: Annotated[Branding, Depends(get_branding)],
) -> GetWebAppManifest:
    return GetWebAppManifest(
        guard,
        branding=branding,
        public_origin=get_api_settings().public_origin,
    )


async def get_version_detail_sources(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> AsyncIterator[VersionDetailSources]:
    """Read the build and the stored release check through a short-lived session."""
    async with session_factory() as session:
        yield VersionDetailSources(
            app_info=PackageAppInfoAdapter(),
            updates=SqlAlchemyUpdateCheckStore(session),
        )


async def get_release_channel() -> ReleaseChannel:
    """The channel the instance follows, from the deployment or an administrator."""
    return ReleaseChannel(await get_settings_reader().get(RELEASE_CHANNEL))


def get_update_checks_enabled() -> bool:
    """Whether the deployment lets this instance look for newer builds."""
    return get_release_settings().check_enabled


def get_get_version_detail_use_case(
    sources: Annotated[VersionDetailSources, Depends(get_version_detail_sources)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetVersionDetail:
    return GetVersionDetail(sources, guard)


def get_check_for_updates_use_case(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> CheckForUpdates:
    return CheckForUpdates(
        create_system_uow(session_factory),
        guard,
        app_info=PackageAppInfoAdapter(),
        provider=release_provider(),
        images=image_provider(),
        enabled=get_release_settings().check_enabled,
    )


def get_run_browser_check_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> RunBrowserCheck:
    return RunBrowserCheck(guard)
