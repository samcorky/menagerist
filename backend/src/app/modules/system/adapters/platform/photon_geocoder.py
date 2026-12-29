"""`Geocoder` over Photon (https://github.com/komoot/photon), which needs no key.

Photon is built for place search over OpenStreetMap data. The public instance asks
for fair use and promises nothing; anyone can run their own and point at it.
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
    PlaceMatch,
)
from app.shared_kernel.outbound_http import OutboundService
from app.shared_kernel.outbound_reply import (
    OutboundReplyError,
    ReplyProblem,
    checked_get,
    json_object,
)

if TYPE_CHECKING:
    from app.shared_kernel.outbound_http import OutboundHttp

logger = structlog.get_logger()

_MAX_BODY_BYTES: Final = 524_288
# Photon's dumps carry English, German, French and local names.
_LANGUAGE: Final = "en"
_UNAVAILABLE: Final = "The address lookup could not be reached. Try again later."
_BUSY: Final = "The address lookup asked Menagerist to wait. Try again shortly."


class PhotonGeocoder:
    """Asks the Photon instance an administrator chose."""

    def __init__(self, http: OutboundHttp, base_url: str) -> None:
        self._http = http.for_service(OutboundService.PHOTON)
        self._base = base_url.rstrip("/")

    async def search(self, text: str) -> list[PlaceMatch]:
        """Return the best matches for `text`."""
        features = await self._features(
            "api", {"q": text, "limit": MAX_PLACE_MATCHES, "lang": _LANGUAGE}
        )
        matches = [_match(feature, named=True) for feature in features]
        return [m for m in matches if m is not None]

    async def reverse(self, lat: float, lon: float) -> PlaceMatch | None:
        """Return the address nearest the point, leaving out what trades there."""
        features = await self._features(
            "reverse",
            {"lat": str(lat), "lon": str(lon), "limit": 1, "lang": _LANGUAGE},
        )
        return _match(features[0], named=False) if features else None

    async def _features(
        self, path: str, params: Mapping[str, str | int]
    ) -> list[object]:
        try:
            response = await checked_get(
                self._http,
                f"{self._base}/{path}",
                host=urlsplit(self._base).hostname,
                params=params,
                max_bytes=_MAX_BODY_BYTES,
                admin_configured=True,
            )
            features = json_object(response).get("features")
        except OutboundReplyError as exc:
            # Never the question: it is somebody's address.
            logger.warning("address lookup failed", problem=exc.problem)
            if exc.problem is ReplyProblem.RATE_LIMITED:
                raise AddressLookupBusyError(
                    _BUSY, retry_after=exc.retry_after
                ) from exc
            raise AddressLookupUnavailableError(_UNAVAILABLE) from exc
        if not isinstance(features, list):
            raise AddressLookupUnavailableError(_UNAVAILABLE)
        return features


def _match(feature: object, *, named: bool) -> PlaceMatch | None:
    """One GeoJSON feature as a match; None for one with no point or no words."""
    if not isinstance(feature, Mapping):
        return None
    geometry, properties = feature.get("geometry"), feature.get("properties")
    if not isinstance(geometry, Mapping) or not isinstance(properties, Mapping):
        return None
    point = geometry.get("coordinates")
    if not (isinstance(point, list) and len(point) == 2):
        return None
    lon, lat = point
    if not (_degrees(lat, 90) and _degrees(lon, 180)):
        return None
    label = _label(properties, named=named)
    if not label:
        return None
    return PlaceMatch(
        lat=float(lat),
        lon=float(lon),
        label=label,
        country=_part(properties, "country"),
        region=_part(properties, "state"),
        city=_city(properties),
    )


def _part(properties: Mapping[object, object], key: str) -> str | None:
    value = properties.get(key)
    return value.strip()[:MAX_PLACE_TEXT] or None if isinstance(value, str) else None


def _city(properties: Mapping[object, object]) -> str | None:
    """The town or city: the one the place is in, or the place when it is one."""
    named = "name" if properties.get("type") == "city" else None
    return _part(properties, "city") or (_part(properties, named) if named else None)


def _degrees(value: object, limit: int) -> bool:
    return isinstance(value, int | float) and -limit <= value <= limit


def _label(properties: Mapping[object, object], *, named: bool) -> str:
    """The parts a person would write, from the nearest outwards, without repeats."""

    def text(key: str) -> str:
        value = properties.get(key)
        return value.strip() if isinstance(value, str) else ""

    street = " ".join(p for p in (text("housenumber"), text("street")) if p)
    parts = [
        text("name") if named or not street else "",
        street,
        text("city") or text("district"),
        text("county"),
        text("state"),
        text("postcode"),
        text("country"),
    ]
    return ", ".join(dict.fromkeys(p for p in parts if p))[:MAX_PLACE_TEXT]
