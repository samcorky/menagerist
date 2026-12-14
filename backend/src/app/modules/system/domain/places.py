"""Places found by name or address, and the ways looking one up can fail."""

from dataclasses import dataclass

from app.shared_kernel.errors import (
    ConflictError,
    TooManyRequestsError,
    UnavailableError,
    ValidationError,
)
from app.shared_kernel.outline import Outline, contains

MAX_PLACE_TEXT = 200
MAX_PLACE_MATCHES = 5


@dataclass(frozen=True, kw_only=True)
class PlaceMatch:
    """One answer: a point and what the lookup service calls it."""

    lat: float
    lon: float
    label: str
    country: str | None = None
    region: str | None = None
    city: str | None = None


@dataclass(frozen=True, kw_only=True)
class AreaMatch:
    """One answer: an outline and what the lookup service calls it."""

    label: str
    outline: Outline


def outline_query(text: str) -> str:
    """The words to find a place's outline by: its own name and its country.

    The parts between are ones one service writes and another may not know.
    """
    parts = [part for part in (p.strip() for p in text.split(",")) if part]
    return ", ".join([parts[0], parts[-1]] if len(parts) > 2 else parts)


def areas_round(found: list[AreaMatch], lat: float, lon: float) -> list[AreaMatch]:
    """The matches whose outline the point is inside, best first as they came."""
    return [area for area in found if contains(area.outline, lat, lon)]


class AddressLookupOffError(ConflictError):
    """No lookup service has been set up."""


class AddressLookupUnavailableError(UnavailableError):
    """The lookup service could not be reached, or its reply could not be read."""


class AddressLookupBusyError(TooManyRequestsError):
    """Lookups are already going out as fast as the service should be asked."""


class InvalidPlaceQueryError(ValidationError):
    """There is nothing to look up, or the position is not on the globe."""
