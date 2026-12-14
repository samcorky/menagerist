"""Places a source names without saying where they are.

Such a value is `{"label": ...}` alone. A person looks it up and chooses a match, which
stands in for it in the review and in what is written, so nothing is placed on the map
that they did not pick.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.shared_kernel.place_parts import PLACE_PARTS

if TYPE_CHECKING:
    from collections.abc import Mapping


@dataclass(frozen=True, kw_only=True)
class ChosenPlace:
    """The match a person chose for a name."""

    lat: float
    lon: float
    label: str
    country: str | None = None
    region: str | None = None
    city: str | None = None


def needs_lookup(value: object) -> bool:
    """Whether `value` names a place and has no point."""
    return isinstance(value, dict) and bool(value.get("label")) and "lat" not in value


def _value(place: ChosenPlace) -> dict[str, object]:
    """The place as a location field keeps it."""
    parts = {part: getattr(place, part) for part in PLACE_PARTS}
    return {
        "lat": place.lat,
        "lon": place.lon,
        "label": place.label,
        **{part: value for part, value in parts.items() if value},
    }


def with_places(
    fields: Mapping[str, object], chosen: Mapping[str, ChosenPlace]
) -> dict[str, object]:
    """Return the record's fields with each chosen place in the name's stead.

    Only a name without a point is replaced: a point the source gives stands.
    """
    return {
        name: _value(place)
        if (place := chosen.get(name)) is not None and needs_lookup(value)
        else value
        for name, value in fields.items()
    }
