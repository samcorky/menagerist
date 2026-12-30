from collections.abc import AsyncIterator
from functools import lru_cache
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.data_size_check import DataSizeCheck
from app.entrypoints.api.shared.bridges.enrichment_queue_check import (
    EnrichmentQueueCheck,
)
from app.entrypoints.api.shared.bridges.enrichment_sources_check import (
    EnrichmentSourcesCheck,
)
from app.entrypoints.api.shared.bridges.metrics_reader import SqlMetricsReader
from app.entrypoints.api.shared.bridges.scheduler_jobs_check import SchedulerJobsCheck
from app.entrypoints.api.shared.bridges.scheduler_worker_check import (
    SchedulerWorkerCheck,
)
from app.entrypoints.api.shared.bridges.sign_in_protection_check import (
    SignInProtectionCheck,
)
from app.entrypoints.api.shared.settings_reader import get_settings_reader
from app.modules.system.adapters.api.area_lookup_dependencies import get_area_lookup
from app.modules.system.adapters.api.geocoder_dependencies import get_geocoder
from app.modules.system.adapters.persistence.process_metrics_store import (
    SqlAlchemyProcessMetricsStore,
)
from app.modules.system.adapters.persistence.unit_of_work import create_system_uow
from app.modules.system.adapters.persistence.update_check_store import (
    SqlAlchemyUpdateCheckStore,
)
from app.modules.system.adapters.platform.app_info_adapter import PackageAppInfoAdapter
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
from app.modules.system.application.get_metrics import GetMetrics, MetricsSources
from app.modules.system.application.get_version import GetVersion
from app.modules.system.application.get_version_detail import (
    GetVersionDetail,
    VersionDetailSources,
)
from app.modules.system.application.get_web_app_manifest import GetWebAppManifest
from app.modules.system.application.look_up_areas import LookUpAreas
from app.modules.system.application.look_up_places import LookUpPlaces
from app.modules.system.application.run_browser_check import RunBrowserCheck
from app.modules.system.application.setting_keys import (
    BACKUP_MIN_FREE_SPACE,
    BRANDING_DESCRIPTION,
    BRANDING_NAME,
    BRANDING_SHORT_NAME,
    MAP_TILE_ATTRIBUTION,
    MAP_TILE_MAX_ZOOM,
    MAP_TILE_URL,
    MEDIA_MIN_FREE_SPACE,
    RELEASE_CHANNEL,
)
from app.modules.system.domain.branding import Branding
from app.modules.system.domain.map_tiles import MapTiles
from app.modules.system.domain.release import ReleaseChannel
from app.modules.system.ports.area_lookup import AreaLookup
from app.modules.system.ports.geocoder import Geocoder
from app.platform.app_info import load_app_info
from app.platform.config.api import get_api_settings
from app.platform.config.backup import get_backup_settings
from app.platform.config.media import get_media_settings
from app.platform.config.outbound_http import get_outbound_http_settings
from app.platform.config.release import get_release_settings
from app.platform.database import get_probe_session_factory, get_session_factory
from app.platform.storage_probe import storage_directories
from app.platform.units import data_size_bytes

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.system.ports.readiness_check import ReadinessCheck
    from app.shared_kernel.access_guard import AccessGuard


def get_get_health_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetHealth:
    return GetHealth(guard)


async def _storage_limits() -> dict[str, int]:
    """The free space each storage area must keep, in bytes, as last saved.

    Media also covers the avatars folder inside it; backups cover the staging folder.
    """
    reader = get_settings_reader()
    media = data_size_bytes(await reader.get(MEDIA_MIN_FREE_SPACE))
    backup = data_size_bytes(await reader.get(BACKUP_MIN_FREE_SPACE))
    return {
        "media": media,
        "avatars": media,
        "backup": backup,
        "backupStaging": backup,
    }


@lru_cache(maxsize=1)
def get_storage_check() -> StorageCheck:
    """Return the process-wide storage check and its cached probe results."""
    return StorageCheck(
        storage_directories(get_media_settings(), get_backup_settings()),
        limits=_storage_limits,
    )


def _readiness_registry(
    session_factory: async_sessionmaker[AsyncSession], *, detailed: bool = False
) -> ReadinessCheckRegistry:
    """The readiness checks; `detailed` adds what only administrators are shown.

    That part can warn but never fail, so leaving it out of the public probe, which
    anyone can poll, saves its cost without changing the answer.
    """
    details: list[ReadinessCheck] = [DataSizeCheck(session_factory)] if detailed else []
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
            SchedulerJobsCheck(
                session_factory,
                public_origin=get_api_settings().public_origin,
                advice=detailed,
            ),
            SignInProtectionCheck(
                session_factory, public_origin=get_api_settings().public_origin
            ),
            EnrichmentSourcesCheck(),
            EnrichmentQueueCheck(),
            *details,
        ]
    )


def get_readiness_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the sessions the readiness checks use: a connection of their own."""
    return get_probe_session_factory()


def get_get_health_ready_use_case(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_readiness_session_factory)
    ],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetHealthReady:
    return GetHealthReady(_readiness_registry(session_factory), guard)


def get_get_health_ready_detail_use_case(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_readiness_session_factory)
    ],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetHealthReadyDetail:
    registry = _readiness_registry(session_factory, detailed=True)
    return GetHealthReadyDetail(registry, guard)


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


def get_look_up_places_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    geocoder: Annotated[Geocoder | None, Depends(get_geocoder)],
) -> LookUpPlaces:
    return LookUpPlaces(guard, geocoder=geocoder)


def get_look_up_areas_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    areas: Annotated[AreaLookup | None, Depends(get_area_lookup)],
) -> LookUpAreas:
    return LookUpAreas(guard, areas=areas)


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


async def get_get_metrics_use_case(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> AsyncIterator[GetMetrics]:
    async with session_factory() as session:
        yield GetMetrics(
            MetricsSources(
                reader=SqlMetricsReader(
                    session_factory,
                    lambda: storage_directories(
                        get_media_settings(), get_backup_settings()
                    ),
                ),
                app_info=PackageAppInfoAdapter(),
                process_metrics=SqlAlchemyProcessMetricsStore(session),
                enabled=get_api_settings().metrics_enabled,
            ),
            guard,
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
