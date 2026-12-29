"""`AreaLookup` over Nominatim (https://nominatim.org), which needs no key.

The public instance has a usage policy that this has to keep to
(https://operations.osmfoundation.org/policies/nominatim/): no more than one request
a second, only searches a person asks for (never as they type, never in bulk), results
kept rather than asked for again, and a User-Agent that names the application. The
throttle and cache are `CachedAreaLookup`; the User-Agent is the outbound client's.
"""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Final
from urllib.parse import urlsplit

import structlog

from app.modules.system.domain.places import (
    MAX_PLACE_MATCHES,
    MAX_PLACE_TEXT,
    AddressLookupBusyError,
    AddressLookupUnavailableError,
    AreaMatch,
)
from app.shared_kernel.outbound_http import OutboundService
from app.shared_kernel.outbound_reply import (
    OutboundReplyError,
    ReplyProblem,
    checked_get,
    json_array,
)
from app.shared_kernel.outline import (
    MAX_OUTLINE_POINTS,
    MIN_RING_POINTS,
    Outline,
    Polygon,
    Ring,
    outline_size,
)

if TYPE_CHECKING:
    from app.shared_kernel.outbound_http import OutboundHttp

logger = structlog.get_logger()

_MAX_BODY_BYTES: Final = 2 * 1024 * 1024
# Degrees: about 100 m, which keeps a forest's outline to a few kilobytes.
_SIMPLIFY: Final = "0.001"
_UNAVAILABLE: Final = "The area lookup could not be reached. Try again later."
_BUSY: Final = "The area lookup asked Menagerist to wait. Try again shortly."


class NominatimAreaLookup:
    """Asks the Nominatim instance an administrator chose."""

    def __init__(self, http: OutboundHttp, base_url: str) -> None:
        self._http = http.for_service(OutboundService.NOMINATIM)
        self._base = base_url.rstrip("/")

    async def search(self, text: str) -> list[AreaMatch]:
        """Return the best matches that have an outline."""
        matches = [_match(found) for found in await self._results(text)]
        return [m for m in matches if m is not None]

    async def _results(self, text: str) -> list[object]:
        try:
            response = await checked_get(
                self._http,
                f"{self._base}/search",
                host=urlsplit(self._base).hostname,
                params={
                    "q": text,
                    "format": "jsonv2",
                    "limit": MAX_PLACE_MATCHES,
                    "polygon_geojson": 1,
                    "polygon_threshold": _SIMPLIFY,
                    "accept-language": "en",
                },
                max_bytes=_MAX_BODY_BYTES,
                admin_configured=True,
            )
            return json_array(response)
        except OutboundReplyError as exc:
            # Never the question: it may say where somebody lives.
            logger.warning("area lookup failed", problem=exc.problem)
            if exc.problem is ReplyProblem.RATE_LIMITED:
                raise AddressLookupBusyError(
                    _BUSY, retry_after=exc.retry_after
                ) from exc
            raise AddressLookupUnavailableError(_UNAVAILABLE) from exc


def _match(found: object) -> AreaMatch | None:
    """One result as a match; None for a point, a line or too fine an outline."""
    if not isinstance(found, Mapping):
        return None
    label, shape = found.get("display_name"), found.get("geojson")
    if not isinstance(label, str) or not isinstance(shape, Mapping):
        return None
    outline = _outline(shape.get("type"), shape.get("coordinates"))
    label = label.strip()[:MAX_PLACE_TEXT]
    if not label or not outline or outline_size(outline) > MAX_OUTLINE_POINTS:
        return None
    return AreaMatch(label=label, outline=outline)


def _outline(kind: object, coordinates: object) -> Outline:
    """A GeoJSON Polygon or MultiPolygon as polygons; empty for anything else."""
    if kind == "Polygon":
        polygons: object = [coordinates]
    elif kind == "MultiPolygon":
        polygons = coordinates
    else:
        return ()
    if not isinstance(polygons, list):
        return ()
    outline: list[Polygon] = []
    for polygon in polygons:
        if not isinstance(polygon, list) or not polygon:
            return ()
        rings: list[Ring] = []
        for raw in polygon:
            ring = _ring(raw)
            if ring is None:
                return ()
            rings.append(ring)
        outline.append(tuple(rings))
    return tuple(outline)


def _ring(raw: object) -> Ring | None:
    if not isinstance(raw, list) or len(raw) < MIN_RING_POINTS:
        return None
    corners: list[tuple[float, float]] = []
    for corner in raw:
        match corner:
            case [int() | float() as lon, int() | float() as lat] if (
                -180 <= lon <= 180 and -90 <= lat <= 90
            ):
                corners.append((float(lon), float(lat)))
            case _:
                return None
    return tuple(corners)
