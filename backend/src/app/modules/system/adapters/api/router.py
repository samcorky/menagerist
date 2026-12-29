import asyncio
import hashlib
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.http.conditional_request import etag_matches
from app.entrypoints.api.shared.http.csrf import verify_csrf
from app.entrypoints.api.shared.http.origin import own_origin
from app.entrypoints.api.shared.http.problem_response import error_response
from app.entrypoints.api.shared.http.prometheus_text import render_metrics
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.system.adapters.api.area_lookup_dependencies import get_area_lookup
from app.modules.system.adapters.api.dependencies import (
    get_check_for_updates_use_case,
    get_describe_place_use_case,
    get_get_about_use_case,
    get_get_health_ready_detail_use_case,
    get_get_health_ready_use_case,
    get_get_health_use_case,
    get_get_map_tiles_use_case,
    get_get_metrics_use_case,
    get_get_version_detail_use_case,
    get_get_version_use_case,
    get_get_web_app_manifest_use_case,
    get_look_up_areas_use_case,
    get_look_up_places_use_case,
    get_release_channel,
    get_run_browser_check_use_case,
    get_update_checks_enabled,
)
from app.modules.system.adapters.api.geocoder_dependencies import get_geocoder
from app.modules.system.application.check_for_updates import (
    CheckForUpdates,
    CheckForUpdatesCommand,
)
from app.modules.system.application.describe_place import (
    DescribePlace,
    DescribePlaceQuery,
)
from app.modules.system.application.get_about import GetAbout, GetAboutQuery
from app.modules.system.application.get_health import GetHealth, GetHealthQuery
from app.modules.system.application.get_health_ready import (
    GetHealthReady,
    GetHealthReadyQuery,
)
from app.modules.system.application.get_health_ready_detail import (
    GetHealthReadyDetail,
    GetHealthReadyDetailQuery,
)
from app.modules.system.application.get_map_tiles import GetMapTiles, GetMapTilesQuery
from app.modules.system.application.get_metrics import GetMetrics, GetMetricsQuery
from app.modules.system.application.get_version import GetVersion, GetVersionQuery
from app.modules.system.application.get_version_detail import (
    GetVersionDetail,
    GetVersionDetailQuery,
)
from app.modules.system.application.get_web_app_manifest import (
    GetWebAppManifest,
    GetWebAppManifestQuery,
)
from app.modules.system.application.look_up_areas import LookUpAreas, LookUpAreasQuery
from app.modules.system.application.look_up_places import (
    LookUpPlaces,
    LookUpPlacesQuery,
)
from app.modules.system.application.run_browser_check import (
    RunBrowserCheck,
    RunBrowserCheckQuery,
)
from app.modules.system.domain.browser_check import BrowserCheckResult, BrowserRequest
from app.modules.system.domain.metrics import MetricsDisabledError
from app.modules.system.domain.places import MAX_PLACE_TEXT, AreaMatch, PlaceMatch
from app.modules.system.domain.readiness import (
    CheckObservation as DomainCheckObservation,
    CheckStatus,
    ReadinessReport,
)
from app.modules.system.domain.release import (
    EdgeComparison,
    ReleaseChannel,
    ReleaseStatus,
    UpdateChecksDisabledError,
)
from app.modules.system.ports.area_lookup import AreaLookup
from app.modules.system.ports.geocoder import Geocoder
from app.platform.request_model import RequestModel
from app.shared_kernel.actor import SYSTEM_ACTOR, Actor
from app.shared_kernel.errors import ForbiddenError

if TYPE_CHECKING:
    from app.modules.system.domain.web_app_manifest import WebAppManifest

# Probes keep their root paths (orchestrators and the Docker healthcheck call them
# with no session); the rest sit under `/api/v1/system`.
probes_router = APIRouter(tags=["System"], route_class=PermissionAwareRoute)
public_router = APIRouter(
    prefix="/system", tags=["System"], route_class=PermissionAwareRoute
)
router = APIRouter(prefix="/system", tags=["System"], route_class=PermissionAwareRoute)
# Lookups ask a service outside, so they are `POST` actions, not reads.
places_router = APIRouter(
    prefix="/places", tags=["Places"], route_class=PermissionAwareRoute
)
# Browsers fetch the manifest from the origin root, outside `/api`.
manifest_router = APIRouter(route_class=PermissionAwareRoute)

_EXAMPLE_ISO = "2026-01-01T00:00:00.000000+00:00"


class ManifestJSONResponse(JSONResponse):
    """JSONResponse with Content-Type: application/manifest+json."""

    media_type = "application/manifest+json"


class HealthJSONResponse(JSONResponse):
    """JSONResponse with Content-Type: application/health+json."""

    media_type = "application/health+json"


class HealthResponse(BaseModel):
    """Liveness status."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"status": "pass"}]})

    status: Annotated[
        Literal["pass"],
        Field(description="Status of the application.", examples=["pass"]),
    ] = "pass"


class CheckObservation(BaseModel):
    """Single health check observation (IETF draft-inadarei-api-health-check-06)."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        json_schema_extra={
            "examples": [
                {
                    "componentType": "datastore",
                    "observedValue": 1.23,
                    "observedUnit": "ms",
                    "status": "pass",
                    "time": _EXAMPLE_ISO,
                }
            ]
        },
    )

    component_type: Annotated[
        str,
        Field(
            description="Component category for this observation.",
            examples=["datastore"],
        ),
    ]
    observed_value: Annotated[
        float | str | None,
        Field(
            description=(
                "Measured quantity or descriptor; null when there is nothing to "
                + "measure, such as no proxy configured."
            ),
            examples=[1.23],
        ),
    ]
    observed_unit: Annotated[
        str,
        Field(
            description="Unit of the observed value.",
            examples=["ms", "percent", "version", "revision"],
        ),
    ]
    status: Annotated[
        Literal["pass", "warn", "fail"],
        Field(
            description="Pass/warn/fail result of this individual check.",
            examples=["pass"],
        ),
    ]
    time: Annotated[
        str,
        Field(
            description="ISO 8601 timestamp when this observation was taken.",
            examples=[_EXAMPLE_ISO],
            json_schema_extra={"format": "date-time"},
        ),
    ]
    output: Annotated[
        str | None,
        Field(
            default=None,
            description="Human-readable detail, set only when status is fail or warn.",
            examples=["check failed"],
        ),
    ] = None
    links: Annotated[
        dict[str, str] | None,
        Field(
            default=None,
            description=(
                "Link relation to absolute URI for a page that explains or fixes"
                + " this check, set only when status is fail or warn."
            ),
            examples=[
                {"related": "https://menagerist.example.com/admin/scheduled-tasks"}
            ],
        ),
    ] = None

    @classmethod
    def from_domain(cls, observation: DomainCheckObservation) -> CheckObservation:
        """Build the API schema from the domain observation."""
        return cls(
            component_type=observation.component_type,
            observed_value=observation.observed_value,
            observed_unit=observation.observed_unit,
            status=observation.status.value,
            time=observation.time.isoformat(),
            output=observation.output,
            links=dict(observation.links) or None,
        )


class ReadyResponse(BaseModel):
    """Readiness status: nothing but pass or fail."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"status": "pass"}]})

    status: Annotated[
        Literal["pass", "fail"],
        Field(
            description="Whether every required dependency is ready.",
            examples=["pass"],
        ),
    ]

    @classmethod
    def from_domain(cls, report: ReadinessReport) -> ReadyResponse:
        """Collapse the report to pass or fail (a warning is still ready)."""
        return cls(status="fail" if report.status is CheckStatus.FAIL else "pass")


class ReadyDetailResponse(BaseModel):
    """Full readiness report (IETF draft-inadarei-api-health-check-06)."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "status": "pass",
                    "checks": {
                        "database:responseTime": [
                            {
                                "componentType": "datastore",
                                "observedValue": 1.23,
                                "observedUnit": "ms",
                                "status": "pass",
                                "time": _EXAMPLE_ISO,
                            }
                        ]
                    },
                }
            ]
        }
    )

    status: Annotated[
        Literal["pass", "warn", "fail"],
        Field(
            description="Overall readiness - fail beats warn beats pass.",
            examples=["pass"],
        ),
    ]
    checks: Annotated[
        dict[str, list[CheckObservation]],
        Field(description="Named check observation lists keyed by component:metric."),
    ]

    @classmethod
    def from_domain(cls, report: ReadinessReport) -> ReadyDetailResponse:
        """Build the API schema from the domain readiness report."""
        return cls(
            status=report.status.value,
            checks={
                key: [CheckObservation.from_domain(obs) for obs in observations]
                for key, observations in report.checks.items()
            },
        )


class VersionResponse(BaseModel):
    """Public application name and version."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"name": "menagerist", "current_version": "1.2.3"}]
        }
    )

    name: Annotated[
        str,
        Field(description="Distribution package name.", examples=["menagerist"]),
    ]
    current_version: Annotated[
        str,
        Field(description="Current version of the application.", examples=["1.2.3"]),
    ]


class MapTilesResponse(BaseModel):
    """Where map tiles are fetched from."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                    "attribution": "© OpenStreetMap contributors",
                    "max_zoom": 19,
                }
            ]
        }
    )

    url: Annotated[
        str, Field(description="Address template with {z}, {x} and {y} placeholders.")
    ]
    attribution: Annotated[str, Field(description="Credit to show on every map.")]
    max_zoom: Annotated[int, Field(description="Highest zoom level served.")]


class MapResponse(BaseModel):
    """What the app needs to draw a map."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "tiles": {
                        "url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                        "attribution": "© OpenStreetMap contributors",
                        "max_zoom": 19,
                    },
                    "address_lookup": True,
                    "area_lookup": False,
                }
            ]
        }
    )

    tiles: Annotated[
        MapTilesResponse | None,
        Field(description="The tile source, or null when no maps are shown."),
    ]
    address_lookup: Annotated[
        bool, Field(description="Whether places can be looked up by name or address.")
    ]
    area_lookup: Annotated[
        bool, Field(description="Whether the outlines of places can be looked up.")
    ]


class PlaceSearchRequest(RequestModel):
    """A place name or address to find."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"text": "Truro"}]})

    text: Annotated[
        str,
        Field(description="A place name or address.", max_length=MAX_PLACE_TEXT),
    ]


class PointAddressRequest(RequestModel):
    """A position to find the address of."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"lat": 51.5033, "lon": -0.1277}]}
    )

    lat: Annotated[float, Field(description="Latitude in degrees.", ge=-90, le=90)]
    lon: Annotated[float, Field(description="Longitude in degrees.", ge=-180, le=180)]


class AreaSearchRequest(RequestModel):
    """The name of a place whose outline is wanted."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"text": "New Forest"}]})

    text: Annotated[
        str, Field(description="The name of a place.", max_length=MAX_PLACE_TEXT)
    ]
    around: Annotated[
        PointAddressRequest | None,
        Field(
            description="The point of the place meant: only outlines round it are "
            + "given."
        ),
    ] = None


class PlaceResponse(BaseModel):
    """A place the lookup service found."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "lat": 51.5034878,
                    "lon": -0.1276965,
                    "label": "10 Downing Street, London, SW1A 2AA, United Kingdom",
                }
            ]
        }
    )

    lat: Annotated[float, Field(description="Latitude in degrees.")]
    lon: Annotated[float, Field(description="Longitude in degrees.")]
    label: Annotated[str, Field(description="What the service calls it.")]
    country: Annotated[str | None, Field(description="Its country, if said.")] = None
    region: Annotated[
        str | None, Field(description="Its state or region, if said.")
    ] = None
    city: Annotated[str | None, Field(description="Its town or city, if said.")] = None


class PlacesResponse(BaseModel):
    """The places that matched, best first."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "places": [
                        {
                            "lat": 50.2632,
                            "lon": -5.051,
                            "label": "Truro, England, United Kingdom",
                        }
                    ]
                }
            ]
        }
    )

    places: Annotated[list[PlaceResponse], Field(description="None when no match.")]


class AddressResponse(BaseModel):
    """The address at a point."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "place": {
                        "lat": 50.2631507,
                        "lon": -5.0509269,
                        "label": "6 Boscawen Street, Truro, TR1 2EL, United Kingdom",
                    }
                }
            ]
        }
    )

    place: Annotated[
        PlaceResponse | None,
        Field(description="Null where there is no address, such as at sea."),
    ]


class AreaResponse(BaseModel):
    """An area the lookup service found."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "label": "New Forest National Park, Hampshire, England",
                    "outline": [
                        [[[-1.8, 50.7], [-1.3, 50.7], [-1.3, 51.0], [-1.8, 50.7]]]
                    ],
                }
            ]
        }
    )

    label: Annotated[str, Field(description="What the service calls it.")]
    outline: Annotated[
        list[list[list[tuple[float, float]]]],
        Field(
            description=(
                "Polygons of rings of [longitude, latitude] corners: each polygon's "
                + "edge, then its holes. A point is inside the area when it is inside "
                + "any polygon."
            )
        ),
    ]


class AreasResponse(BaseModel):
    """The areas that matched, best first."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"areas": []}]})

    areas: Annotated[list[AreaResponse], Field(description="Up to five matches.")]


def _area(match: AreaMatch) -> AreaResponse:
    outline = [[list(ring) for ring in polygon] for polygon in match.outline]
    return AreaResponse(label=match.label, outline=outline)


def _place(match: PlaceMatch) -> PlaceResponse:
    return PlaceResponse(
        lat=match.lat,
        lon=match.lon,
        label=match.label,
        country=match.country,
        region=match.region,
        city=match.city,
    )


class AboutResponse(BaseModel):
    """What the About page shows."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "menagerist",
                    "current_version": "1.2.3",
                    "repository_url": "https://github.com/example/menagerist",
                }
            ]
        }
    )

    name: Annotated[str, Field(description="Distribution package name.")]
    current_version: Annotated[
        str, Field(description="Current version of the application.")
    ]
    repository_url: Annotated[
        str | None,
        Field(description="Where the source is, or null when the build does not say."),
    ]


class EdgeBuildResponse(BaseModel):
    """Whether a development build is the published edge image."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "status": "behind",
                    "installed_revision": "c75e612",
                    "edge_revision": "9fa1e22",
                    "compare_url": "https://github.com/example/menagerist/compare/c75e612...9fa1e22",
                }
            ]
        }
    )

    status: Annotated[
        Literal["current", "behind", "unknown"],
        Field(
            description=(
                "`current` when this build is the published edge image, `behind` "
                + "when edge was built from another revision, `unknown` when edge "
                + "could not be read or this build has no revision to compare. How "
                + "many builds apart they are is not reported: a registry cannot "
                + "say, and a commit count is not a build count."
            )
        ),
    ]
    installed_revision: Annotated[
        str | None,
        Field(description="The shortened revision this build was made from."),
    ] = None
    edge_revision: Annotated[
        str | None,
        Field(description="The shortened revision the edge image was built from."),
    ] = None
    compare_url: Annotated[
        str | None,
        Field(description="Where to read the commits between the two, when behind."),
    ] = None

    @classmethod
    def from_domain(cls, edge: EdgeComparison) -> EdgeBuildResponse:
        """Build the API schema from the domain comparison."""
        return cls(
            status=edge.status.value,
            installed_revision=edge.installed_revision,
            edge_revision=edge.edge_revision,
            compare_url=edge.compare_url,
        )


class ReleaseResponse(BaseModel):
    """What is known about newer releases, from the last stored check."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "channel": "stable",
                    "provider": "github",
                    "status": "update_available",
                    "latest_version": "0.2026.11.0",
                    "url": "https://github.com/example/menagerist/releases/tag/0.2026.11.0",
                    "published_at": _EXAMPLE_ISO,
                    "prerelease": False,
                    "checked_at": _EXAMPLE_ISO,
                    "last_attempt_at": _EXAMPLE_ISO,
                }
            ]
        }
    )

    channel: Annotated[
        Literal["stable", "preview"],
        Field(description="The release channel this instance follows."),
    ]
    provider: Annotated[
        Literal["github"], Field(description="Where releases are looked up.")
    ]
    status: Annotated[
        Literal[
            "update_available",
            "up_to_date",
            "ahead",
            "development",
            "no_release",
            "unknown",
        ],
        Field(
            description=(
                "How this build compares with the newest release on the channel. "
                + "`development` is a development or uncommitted build, which cannot "
                + "be compared; `unknown` means no check has succeeded yet."
            )
        ),
    ]
    latest_version: Annotated[
        str | None,
        Field(description="Newest release on the channel, when one was found."),
    ] = None
    title: Annotated[
        str | None,
        Field(description="That release's title, or its tag when it has none."),
    ] = None
    url: Annotated[
        str | None, Field(description="Where to read that release's notes.")
    ] = None
    published_at: Annotated[
        datetime | None, Field(description="When that release was published.")
    ] = None
    prerelease: Annotated[
        bool | None, Field(description="Whether that release is a prerelease.")
    ] = None
    checked_at: Annotated[
        datetime | None,
        Field(description="When a check last read the release source successfully."),
    ] = None
    last_attempt_at: Annotated[
        datetime | None, Field(description="When a check was last attempted.")
    ] = None
    failure: Annotated[
        Literal["network", "timeout", "rate_limited", "not_found", "bad_response"]
        | None,
        Field(
            description=(
                "Why the last attempt failed, if it did. The last good answer is "
                + "kept and still shown."
            )
        ),
    ] = None

    edge: Annotated[
        EdgeBuildResponse | None,
        Field(
            description=(
                "Whether this build is the current edge image. Only present for a "
                + "development build, where comparing versions says nothing."
            )
        ),
    ] = None

    @classmethod
    def from_domain(cls, status: ReleaseStatus) -> ReleaseResponse:
        """Build the API schema from the domain status."""
        latest = status.latest
        return cls(
            channel=status.channel.value,
            provider="github",
            status=status.status.value,
            latest_version=None if latest is None else latest.version,
            title=None if latest is None else latest.title,
            url=None if latest is None else latest.url,
            published_at=None if latest is None else latest.published_at,
            prerelease=None if latest is None else latest.prerelease,
            checked_at=status.checked_at,
            last_attempt_at=status.last_attempt_at,
            failure=None if status.failure is None else status.failure.value,
            edge=(
                None
                if status.edge is None
                else EdgeBuildResponse.from_domain(status.edge)
            ),
        )


class VersionDetailResponse(VersionResponse):
    """Build and version metadata, for administrators."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "menagerist",
                    "current_version": "1.2.3",
                    "commit_sha": "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
                    "short_sha": "a1b2c3d",
                    "branch": "main",
                    "dirty": False,
                    "build_timestamp": _EXAMPLE_ISO,
                    "migration_head": ["a1b2c3d4e5f6"],
                }
            ]
        }
    )

    commit_sha: Annotated[
        str | None,
        Field(
            default=None,
            description="Full git commit SHA captured at build time.",
            examples=["a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2"],
        ),
    ] = None
    short_sha: Annotated[
        str | None,
        Field(
            default=None,
            description="Abbreviated git commit SHA.",
            examples=["a1b2c3d"],
        ),
    ] = None
    branch: Annotated[
        str | None,
        Field(
            default=None,
            description="Git branch at build time.",
            examples=["main"],
        ),
    ] = None
    dirty: Annotated[
        bool | None,
        Field(
            default=None,
            description="True if uncommitted changes existed at build time.",
            examples=[False],
        ),
    ] = None
    build_timestamp: Annotated[
        datetime | None,
        Field(
            default=None,
            description="UTC timestamp when the package was built.",
            examples=[_EXAMPLE_ISO],
        ),
    ] = None
    migration_head: Annotated[
        list[str],
        Field(
            description="Alembic head revision(s) bundled with this build.",
            examples=[["a1b2c3d4e5f6"]],
        ),
    ]
    release: Annotated[
        ReleaseResponse | None,
        Field(
            default=None,
            description=(
                "Update status from the last stored check. Absent when this build "
                + "names no GitHub repository, so there is nothing to check."
            ),
        ),
    ] = None
    update_checks_enabled: Annotated[
        bool,
        Field(
            description=(
                "Whether the deployment lets this instance look for newer builds. "
                + "False means nothing contacts github.com or ghcr.io, the "
                + "scheduled check is not registered and Check now is unavailable; "
                + "only the deployment can turn it back on."
            ),
            examples=[True],
        ),
    ] = True


def _check_ex(
    unit: str,
    value: float | str = "unknown",
    *,
    status: str = "fail",
    output: str | None = None,
) -> dict[str, object]:
    result: dict[str, object] = {
        "componentType": "datastore",
        "observedValue": value,
        "observedUnit": unit,
        "status": status,
        "time": _EXAMPLE_ISO,
    }
    if output is not None:
        result["output"] = output
    return result


_ERR = "check failed"
_FORBIDDEN = "You do not have permission to do that."

_DETAIL_200: dict[str, object] = {
    "content": {
        "application/health+json": {
            "example": {
                "status": "pass",
                "checks": {
                    "database:responseTime": [_check_ex("ms", 1.23, status="pass")],
                    "database:version": [_check_ex("version", "18.2.1", status="pass")],
                    "database:migrationRevision": [
                        _check_ex("revision", "a1b2c3d4e5f6", status="pass")
                    ],
                    "database:poolUtilization": [
                        _check_ex("percent", 20.0, status="pass")
                    ],
                    "database:size": [_check_ex("bytes", 52428800, status="pass")],
                    "storage:originalFilesSize": [
                        _check_ex("bytes", 1610612736, status="pass")
                    ],
                },
            }
        }
    },
}

_DETAIL_503: dict[str, object] = {
    "description": "One or more dependency checks failed.",
    "model": ReadyDetailResponse,
    "content": {
        "application/health+json": {
            "example": {
                "status": "fail",
                "checks": {
                    "database:responseTime": [_check_ex("ms", output=_ERR)],
                    "database:version": [_check_ex("version", output=_ERR)],
                    "database:migrationRevision": [_check_ex("revision", output=_ERR)],
                    "database:poolUtilization": [
                        _check_ex("percent", 0.0, status="pass")
                    ],
                },
            }
        }
    },
}


@probes_router.get(
    "/health",
    summary="Liveness check",
    operation_id="get_health",
    response_class=HealthJSONResponse,
)
async def get_health(
    use_case: Annotated[GetHealth, Depends(get_get_health_use_case)],
) -> HealthResponse:
    """Report that the process is up and able to accept requests."""
    await use_case.handle(GetHealthQuery(), SYSTEM_ACTOR)
    return HealthResponse()


_PUBLIC_200: dict[str, object] = {
    "content": {"application/health+json": {"example": {"status": "pass"}}},
}

_PUBLIC_503: dict[str, object] = {
    "description": "A required dependency is not ready.",
    "model": ReadyResponse,
    "content": {"application/health+json": {"example": {"status": "fail"}}},
}


@probes_router.get(
    "/health/ready",
    summary="Readiness check",
    operation_id="get_health_ready",
    response_model=ReadyResponse,
    response_class=HealthJSONResponse,
    responses={200: _PUBLIC_200, 503: _PUBLIC_503},
)
async def get_health_ready(
    response: Response,
    use_case: Annotated[GetHealthReady, Depends(get_get_health_ready_use_case)],
) -> ReadyResponse:
    """Report whether the required dependencies are reachable.

    The answer is only pass (200) or fail (503); `/api/v1/system/health/ready/detail`
    has the measurements.
    """
    response.headers["Cache-Control"] = "max-age=10"
    report = await use_case.handle(GetHealthReadyQuery(), SYSTEM_ACTOR)
    if report.status is CheckStatus.FAIL:
        response.status_code = 503
    return ReadyResponse.from_domain(report)


@router.get(
    "/health/ready/detail",
    summary="Readiness check with detail",
    operation_id="get_health_ready_detail",
    response_model=ReadyDetailResponse,
    response_class=HealthJSONResponse,
    response_model_exclude_none=True,
    responses={
        200: _DETAIL_200,
        503: _DETAIL_503,
        **error_response(ForbiddenError, detail=_FORBIDDEN),
    },
)
async def get_health_ready_detail(
    response: Response,
    use_case: Annotated[
        GetHealthReadyDetail, Depends(get_get_health_ready_detail_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> ReadyDetailResponse:
    """Report every readiness check with its observed values (administrators)."""
    report = await use_case.handle(GetHealthReadyDetailQuery(), actor)
    if report.status is CheckStatus.FAIL:
        response.status_code = 503
    return ReadyDetailResponse.from_domain(report)


class ManifestIconResponse(BaseModel):
    """An install icon."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "src": "/icon-192.png",
                    "sizes": "192x192",
                    "type": "image/png",
                    "purpose": "any",
                }
            ]
        }
    )

    src: Annotated[str, Field(description="Address of the icon image.")]
    sizes: Annotated[str, Field(description="Pixel size, as width x height.")]
    type: Annotated[str, Field(description="Media type of the image.")]
    purpose: Annotated[
        str, Field(description="How the icon is used: `any` or `maskable`.")
    ]


class ManifestShortcutResponse(BaseModel):
    """A launcher shortcut."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "Add an item",
                    "short_name": "Add item",
                    "description": "Add something new to your collection",
                    "url": "/items/new",
                    "icons": [
                        {
                            "src": "/shortcut-add-item.png",
                            "sizes": "192x192",
                            "type": "image/png",
                            "purpose": "any",
                        }
                    ],
                }
            ]
        }
    )

    name: Annotated[str, Field(description="Label shown in the launcher menu.")]
    short_name: Annotated[
        str, Field(description="Shorter label for launchers with little room.")
    ]
    description: Annotated[
        str, Field(description="What the shortcut does, for launchers that show it.")
    ]
    url: Annotated[str, Field(description="Address the shortcut opens.")]
    icons: Annotated[
        list[ManifestIconResponse], Field(description="Icons for the shortcut.")
    ]


class ManifestScreenshotResponse(BaseModel):
    """An install-prompt screenshot."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "src": "/screenshot-narrow.png",
                    "sizes": "780x1688",
                    "type": "image/png",
                    "form_factor": "narrow",
                    "label": "Browse your items on a phone",
                }
            ]
        }
    )

    src: Annotated[str, Field(description="Address of the screenshot image.")]
    sizes: Annotated[str, Field(description="Pixel size, as width x height.")]
    type: Annotated[str, Field(description="Media type of the image.")]
    form_factor: Annotated[
        str, Field(description="Screen the shot suits: `narrow` or `wide`.")
    ]
    label: Annotated[str, Field(description="Text alternative for the screenshot.")]


class WebAppManifestResponse(BaseModel):
    """The web app manifest. Field names are the manifest spec's, so snake_case."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "/",
                    "name": "Menagerist",
                    "short_name": "Menagerist",
                    "description": "A self-hosted platform for organising things.",
                    "start_url": "/",
                    "scope": "/",
                    "display": "standalone",
                    "display_override": ["standalone", "minimal-ui"],
                    "orientation": "any",
                    "lang": "en-GB",
                    "dir": "ltr",
                    "categories": ["productivity"],
                    "background_color": "#ffffff",
                    "theme_color": "#ffffff",
                    "icons": [],
                    "shortcuts": [],
                    "screenshots": [],
                }
            ]
        }
    )

    id: Annotated[
        str,
        Field(description="Stable identity of the app; changing it forks installs."),
    ]
    name: Annotated[str, Field(description="Full name of the installed app.")]
    short_name: Annotated[str, Field(description="Name shown where space is tight.")]
    description: Annotated[str, Field(description="What the app is for.")]
    start_url: Annotated[str, Field(description="Address a launched app opens.")]
    scope: Annotated[str, Field(description="Addresses that belong to the app.")]
    display: Annotated[str, Field(description="Preferred display mode.")]
    display_override: Annotated[
        list[str], Field(description="Display modes to try, in order of preference.")
    ]
    orientation: Annotated[str, Field(description="Preferred screen orientation.")]
    lang: Annotated[str, Field(description="Language of the manifest's text.")]
    dir: Annotated[str, Field(description="Text direction of the manifest's text.")]
    categories: Annotated[
        list[str], Field(description="Categories that describe the app.")
    ]
    background_color: Annotated[str, Field(description="Splash screen colour.")]
    theme_color: Annotated[str, Field(description="Title bar colour.")]
    icons: Annotated[list[ManifestIconResponse], Field(description="Install icons.")]
    shortcuts: Annotated[
        list[ManifestShortcutResponse], Field(description="Launcher shortcuts.")
    ]
    screenshots: Annotated[
        list[ManifestScreenshotResponse],
        Field(description="Screenshots for install prompts."),
    ]

    @classmethod
    def from_domain(cls, manifest: WebAppManifest) -> WebAppManifestResponse:
        """Build the response from the domain manifest."""
        return cls(
            id=manifest.id,
            name=manifest.name,
            short_name=manifest.short_name,
            description=manifest.description,
            start_url=manifest.start_url,
            scope=manifest.scope,
            display=manifest.display,
            display_override=list(manifest.display_override),
            orientation=manifest.orientation,
            lang=manifest.lang,
            dir=manifest.dir,
            categories=list(manifest.categories),
            background_color=manifest.background_color,
            theme_color=manifest.theme_color,
            icons=[ManifestIconResponse(**vars(i)) for i in manifest.icons],
            shortcuts=[
                ManifestShortcutResponse(
                    name=s.name,
                    short_name=s.short_name,
                    description=s.description,
                    url=s.url,
                    icons=[ManifestIconResponse(**vars(i)) for i in s.icons],
                )
                for s in manifest.shortcuts
            ],
            screenshots=[
                ManifestScreenshotResponse(**vars(s)) for s in manifest.screenshots
            ],
        )


@manifest_router.get(
    "/manifest.webmanifest",
    tags=["System"],
    summary="Web app manifest",
    operation_id="get_web_app_manifest",
    response_model=WebAppManifestResponse,
    response_class=ManifestJSONResponse,
    responses={
        200: {
            "description": "The manifest, revalidated by `ETag` on each use.",
            "headers": {"ETag": {"schema": {"type": "string"}}},
        },
        304: {"description": "Not modified: `If-None-Match` matched, so no body."},
    },
)
async def get_web_app_manifest(
    request: Request,
    use_case: Annotated[GetWebAppManifest, Depends(get_get_web_app_manifest_use_case)],
) -> WebAppManifestResponse | Response:
    """Serve the manifest browsers read to install the instance as an app.

    It sets its own caching, as the API default of `no-store` would stop browsers
    keeping it: they revalidate by ETag on each use instead.
    """
    manifest = await use_case.handle(GetWebAppManifestQuery(), SYSTEM_ACTOR)
    body = WebAppManifestResponse.from_domain(manifest).model_dump_json(
        exclude_none=True
    )
    etag = f'"{hashlib.sha256(body.encode()).hexdigest()[:32]}"'
    headers = {"Cache-Control": "no-cache", "ETag": etag}
    if etag_matches(request.headers.get("If-None-Match"), etag):
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/manifest+json", headers=headers)


@public_router.get(
    "/version",
    summary="Application version",
    operation_id="get_version",
)
async def get_version(
    use_case: Annotated[GetVersion, Depends(get_get_version_use_case)],
) -> VersionResponse:
    """Report the name and version of the running instance."""
    app_info = await use_case.handle(GetVersionQuery(), SYSTEM_ACTOR)
    return VersionResponse(name=app_info.name, current_version=app_info.version)


@router.get(
    "/about",
    summary="About this application",
    operation_id="get_about",
)
async def get_about(
    use_case: Annotated[GetAbout, Depends(get_get_about_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> AboutResponse:
    """Report the version and where the source lives, to anyone signed in."""
    app_info = await use_case.handle(GetAboutQuery(), actor)
    return AboutResponse(
        name=app_info.name,
        current_version=app_info.version,
        repository_url=app_info.repository_url,
    )


@router.get(
    "/map",
    summary="Where map tiles come from",
    operation_id="get_map_source",
)
async def get_map_source(
    use_case: Annotated[GetMapTiles, Depends(get_get_map_tiles_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    geocoder: Annotated[Geocoder | None, Depends(get_geocoder)],
    areas: Annotated[AreaLookup | None, Depends(get_area_lookup)],
) -> MapResponse:
    """Tell anyone signed in which map services an administrator chose, if any."""
    tiles = await use_case.handle(GetMapTilesQuery(), actor)
    return MapResponse(
        tiles=None
        if tiles is None
        else MapTilesResponse(
            url=tiles.url,
            attribution=tiles.attribution,
            max_zoom=tiles.max_zoom,
        ),
        address_lookup=geocoder is not None,
        area_lookup=areas is not None,
    )


@places_router.post(
    "/search",
    summary="Find places by name or address",
    operation_id="look_up_places",
)
async def look_up_places(
    payload: PlaceSearchRequest,
    use_case: Annotated[LookUpPlaces, Depends(get_look_up_places_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> PlacesResponse:
    """Ask the lookup service an administrator chose; the words are sent to it."""
    found = await use_case.handle(LookUpPlacesQuery(text=payload.text), actor)
    return PlacesResponse(places=[_place(match) for match in found])


@places_router.post(
    "/outlines",
    summary="Find the outline of a place by name",
    operation_id="look_up_areas",
)
async def look_up_areas(
    payload: AreaSearchRequest,
    use_case: Annotated[LookUpAreas, Depends(get_look_up_areas_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> AreasResponse:
    """Ask the area service an administrator chose; the name is sent to it."""
    point = payload.around
    around = None if point is None else (point.lat, point.lon)
    query = LookUpAreasQuery(text=payload.text, around=around)
    found = await use_case.handle(query, actor)
    return AreasResponse(areas=[_area(match) for match in found])


@places_router.post(
    "/address",
    summary="Find the address at a point",
    operation_id="describe_place",
)
async def describe_place(
    payload: PointAddressRequest,
    use_case: Annotated[DescribePlace, Depends(get_describe_place_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> AddressResponse:
    """Ask the lookup service an administrator chose; the position is sent to it."""
    query = DescribePlaceQuery(lat=payload.lat, lon=payload.lon)
    found = await use_case.handle(query, actor)
    return AddressResponse(place=None if found is None else _place(found))


@router.get(
    "/version/detail",
    summary="Application version with build provenance",
    operation_id="get_version_detail",
    response_model_exclude_none=True,
    responses=error_response(ForbiddenError, detail=_FORBIDDEN),
)
async def get_version_detail(
    use_case: Annotated[GetVersionDetail, Depends(get_get_version_detail_use_case)],
    channel: Annotated[ReleaseChannel, Depends(get_release_channel)],
    checks_enabled: Annotated[bool, Depends(get_update_checks_enabled)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> VersionDetailResponse:
    """Report version, build provenance and update status (administrators).

    The update status is the last stored check; reading it contacts nothing.
    """
    detail = await use_case.handle(GetVersionDetailQuery(channel=channel), actor)
    app_info = detail.app_info
    return VersionDetailResponse(
        name=app_info.name,
        current_version=app_info.version,
        commit_sha=app_info.commit_sha,
        short_sha=app_info.short_sha,
        branch=app_info.branch,
        dirty=app_info.dirty,
        build_timestamp=app_info.build_timestamp,
        migration_head=list(app_info.migration_head),
        release=(
            None
            if detail.release is None
            else ReleaseResponse.from_domain(detail.release)
        ),
        update_checks_enabled=checks_enabled,
    )


_METRICS_EXAMPLE = """\
# HELP menagerist_info The installed version.
# TYPE menagerist_info gauge
menagerist_info{version="1.2.3"} 1.0
# HELP menagerist_job_runs Kept scheduled-job runs, by job and state. Old runs are pruned.
# TYPE menagerist_job_runs gauge
menagerist_job_runs{job="backup",status="succeeded"} 12.0
# HELP menagerist_job_last_success_timestamp_seconds When each scheduled job last finished successfully.
# TYPE menagerist_job_last_success_timestamp_seconds gauge
menagerist_job_last_success_timestamp_seconds{job="backup"} 1.796094e+09
# HELP menagerist_sign_in_locked Sign-in locks held now: accounts, unknown names and client addresses.
# TYPE menagerist_sign_in_locked gauge
menagerist_sign_in_locked{kind="account"} 0.0
menagerist_sign_in_locked{kind="unknown_name"} 3.0
menagerist_sign_in_locked{kind="address"} 1.0
# HELP menagerist_worker_last_heartbeat_timestamp_seconds When a scheduler worker last reported in.
# TYPE menagerist_worker_last_heartbeat_timestamp_seconds gauge
menagerist_worker_last_heartbeat_timestamp_seconds 1.798192e+09
# HELP menagerist_storage_free_bytes Free space on the disk behind each storage area.
# TYPE menagerist_storage_free_bytes gauge
menagerist_storage_free_bytes{area="media"} 5.3687091e+10
# HELP menagerist_items Items that are not in the bin.
# TYPE menagerist_items gauge
menagerist_items 1523.0
# HELP menagerist_users People with an account.
# TYPE menagerist_users gauge
menagerist_users 2.0
# HELP menagerist_media_bytes Size of the stored original files.
# TYPE menagerist_media_bytes gauge
menagerist_media_bytes 2.147483648e+09
# HELP menagerist_database_bytes Size of the database on disk.
# TYPE menagerist_database_bytes gauge
menagerist_database_bytes 5.24288e+07
# HELP menagerist_http_requests_total API requests handled, by method, route pattern and status class.
# TYPE menagerist_http_requests_total counter
menagerist_http_requests_total{method="GET",route="/api/v1/me",status_class="2xx"} 40.0
# HELP menagerist_http_request_duration_seconds Time until the response started, by method and route pattern.
# TYPE menagerist_http_request_duration_seconds histogram
menagerist_http_request_duration_seconds_bucket{le="0.005",method="GET",route="/api/v1/me"} 0.0
menagerist_http_request_duration_seconds_bucket{le="0.01",method="GET",route="/api/v1/me"} 0.0
menagerist_http_request_duration_seconds_bucket{le="0.025",method="GET",route="/api/v1/me"} 12.0
menagerist_http_request_duration_seconds_bucket{le="0.05",method="GET",route="/api/v1/me"} 31.0
menagerist_http_request_duration_seconds_bucket{le="0.1",method="GET",route="/api/v1/me"} 38.0
menagerist_http_request_duration_seconds_bucket{le="0.25",method="GET",route="/api/v1/me"} 40.0
menagerist_http_request_duration_seconds_bucket{le="0.5",method="GET",route="/api/v1/me"} 40.0
menagerist_http_request_duration_seconds_bucket{le="1.0",method="GET",route="/api/v1/me"} 40.0
menagerist_http_request_duration_seconds_bucket{le="2.5",method="GET",route="/api/v1/me"} 40.0
menagerist_http_request_duration_seconds_bucket{le="5.0",method="GET",route="/api/v1/me"} 40.0
menagerist_http_request_duration_seconds_bucket{le="10.0",method="GET",route="/api/v1/me"} 40.0
menagerist_http_request_duration_seconds_bucket{le="30.0",method="GET",route="/api/v1/me"} 40.0
menagerist_http_request_duration_seconds_bucket{le="+Inf",method="GET",route="/api/v1/me"} 40.0
menagerist_http_request_duration_seconds_count{method="GET",route="/api/v1/me"} 40.0
menagerist_http_request_duration_seconds_sum{method="GET",route="/api/v1/me"} 1.37
# HELP menagerist_outbound_requests_total Requests made to other services, by service and status class.
# TYPE menagerist_outbound_requests_total counter
menagerist_outbound_requests_total{service="tmdb",status_class="2xx"} 12.0
# HELP menagerist_outbound_request_duration_seconds Time until a request to another service finished, redirects included.
# TYPE menagerist_outbound_request_duration_seconds histogram
menagerist_outbound_request_duration_seconds_bucket{le="0.05",service="tmdb"} 0.0
menagerist_outbound_request_duration_seconds_bucket{le="0.1",service="tmdb"} 0.0
menagerist_outbound_request_duration_seconds_bucket{le="0.25",service="tmdb"} 5.0
menagerist_outbound_request_duration_seconds_bucket{le="0.5",service="tmdb"} 10.0
menagerist_outbound_request_duration_seconds_bucket{le="1.0",service="tmdb"} 12.0
menagerist_outbound_request_duration_seconds_bucket{le="2.5",service="tmdb"} 12.0
menagerist_outbound_request_duration_seconds_bucket{le="5.0",service="tmdb"} 12.0
menagerist_outbound_request_duration_seconds_bucket{le="10.0",service="tmdb"} 12.0
menagerist_outbound_request_duration_seconds_bucket{le="30.0",service="tmdb"} 12.0
menagerist_outbound_request_duration_seconds_bucket{le="60.0",service="tmdb"} 12.0
menagerist_outbound_request_duration_seconds_bucket{le="+Inf",service="tmdb"} 12.0
menagerist_outbound_request_duration_seconds_count{service="tmdb"} 12.0
menagerist_outbound_request_duration_seconds_sum{service="tmdb"} 3.9
"""  # noqa: E501 - lines of the Prometheus text format cannot be wrapped


@router.get(
    "/metrics",
    summary="Prometheus metrics",
    operation_id="get_metrics",
    response_class=PlainTextResponse,
    responses={
        200: {
            "description": "Metrics in the Prometheus text format.",
            "content": {
                "text/plain": {
                    "schema": {
                        "type": "string",
                        "description": "One line per series, after its help and type.",
                    },
                    "example": _METRICS_EXAMPLE,
                }
            },
        },
        **error_response(ForbiddenError, detail=_FORBIDDEN),
        **error_response(
            MetricsDisabledError,
            detail="Metrics are not turned on for this deployment.",
        ),
    },
)
async def get_metrics(
    use_case: Annotated[GetMetrics, Depends(get_get_metrics_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> Response:
    """Report requests, scheduled-job runs, storage and totals (administrators).

    Off unless the deployment sets `MENAGERIST_API_METRICS_ENABLED`; then it answers
    404. Read it with a personal access token that has `system:metrics:read`, as a
    monitoring system cannot sign in. Nothing is labelled by person, item or path.
    """
    metrics = await use_case.handle(GetMetricsQuery(), actor)
    return Response(
        await asyncio.to_thread(render_metrics, metrics),
        media_type="text/plain; version=0.0.4; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@router.post(
    "/version/check",
    summary="Check for a newer release",
    operation_id="check_for_updates",
    status_code=204,
    dependencies=[Depends(verify_csrf)],
    responses={
        **error_response(ForbiddenError, detail=_FORBIDDEN),
        **error_response(
            UpdateChecksDisabledError,
            detail="Update checks are turned off by the deployment.",
        ),
    },
)
async def check_for_updates(
    use_case: Annotated[CheckForUpdates, Depends(get_check_for_updates_use_case)],
    channel: Annotated[ReleaseChannel, Depends(get_release_channel)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> Response:
    """Look for a newer release now (administrators).

    The result is stored: read it from `GET /system/version/detail`. A failed
    check is recorded there, not raised. A repeat within a minute answers from the
    stored result without contacting GitHub again. A development build also has the
    published edge image read, from `ghcr.io`.

    Answers 409 when the deployment has turned update checks off, in which case
    nothing is contacted.
    """
    await use_case.handle(
        CheckForUpdatesCommand(channel=channel, now=datetime.now(UTC)), actor
    )
    return Response(status_code=204)


class BrowserCheckResponse(BaseModel):
    """Whether the browser's own headers reached the app intact."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "status": "pass",
                    "sec_fetch_site": "same-origin",
                    "origin": "https://menagerist.example",
                    "seen_origin": "https://menagerist.example",
                }
            ]
        }
    )

    status: Annotated[
        Literal["pass", "warn", "fail"],
        Field(description="Whether the headers arrived intact.", examples=["pass"]),
    ]
    sec_fetch_site: Annotated[
        str | None,
        Field(
            description="The Sec-Fetch-Site header the app received, if any.",
            examples=["same-origin"],
        ),
    ]
    origin: Annotated[
        str | None,
        Field(
            description="The Origin header the app received, if any.",
            examples=["https://menagerist.example"],
        ),
    ]
    seen_origin: Annotated[
        str,
        Field(
            description="The origin the app rebuilt from the request.",
            examples=["https://menagerist.example"],
        ),
    ]
    output: Annotated[
        str | None,
        Field(description="What to check, set only when status is warn or fail."),
    ] = None

    @classmethod
    def from_domain(cls, result: BrowserCheckResult) -> BrowserCheckResponse:
        """Build the API schema from the domain result."""
        return cls(
            status=result.status.value,
            sec_fetch_site=result.sec_fetch_site,
            origin=result.origin,
            seen_origin=result.seen_origin,
            output=result.output,
        )


# A POST on purpose: verify_csrf skips safe methods, and a request that lost the
# browser's headers is refused there with `csrf_failed`, before this runs. The
# /api/v1 router applies it; the route repeats it so it holds if mounted elsewhere.
@router.post(
    "/browser",
    summary="Browser header check",
    operation_id="run_browser_check",
    dependencies=[Depends(verify_csrf)],
    response_model_exclude_none=True,
    responses=error_response(ForbiddenError, detail=_FORBIDDEN),
)
async def run_browser_check(
    request: Request,
    response: Response,
    use_case: Annotated[RunBrowserCheck, Depends(get_run_browser_check_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> BrowserCheckResponse:
    """Report whether the browser's origin headers reach the app (administrators).

    Call it from a browser: a `403` `csrf_failed` answer means the headers were
    removed on the way in.
    """
    response.headers["Cache-Control"] = "no-store"
    result = await use_case.handle(
        RunBrowserCheckQuery(
            request=BrowserRequest(
                sec_fetch_site=request.headers.get("Sec-Fetch-Site"),
                origin=request.headers.get("Origin"),
                seen_origin=own_origin(request),
            )
        ),
        actor,
    )
    return BrowserCheckResponse.from_domain(result)
