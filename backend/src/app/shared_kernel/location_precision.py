"""How much of a saved place a location field gives away when it leaves the app.

The frontend rounds by the same rule when it shows a place; both read the cases in
`shared/contracts/location-values.json`.
"""

from collections.abc import Mapping
from typing import Any, Final

# Decimal places of a degree: 0.001 is about 110 m, 0.01 about 1.1 km, 0.1 about 11 km.
_PLACES: Final = {"100m": 3, "1km": 2, "10km": 1}


def reduce_place(value: object, precision: object) -> object:
    """Return `value` as a field of `precision` gives it away.

    A reduced place is its rounded point alone: a name such as a street address would
    give the exact place away. Any other precision, or no point, changes nothing.
    """
    places = _PLACES.get(precision) if isinstance(precision, str) else None
    if places is None or not isinstance(value, Mapping):
        return value
    lat, lon = value.get("lat"), value.get("lon")
    if not isinstance(lat, int | float) or not isinstance(lon, int | float):
        return value
    return {"lat": _rounded(lat, places), "lon": _rounded(lon, places)}


def reduce_places(
    values: Mapping[str, Any], schema: Mapping[str, Any] | None
) -> dict[str, Any]:
    """Return `values` with each location field of `schema` reduced, tables too."""
    properties = (schema or {}).get("properties", {})
    reduced = dict(values)
    for key, value in values.items():
        prop = properties.get(key)
        if not isinstance(prop, Mapping):
            continue
        meta = prop.get("x-menagerist", {})
        if meta.get("kind") == "location":
            reduced[key] = reduce_place(value, meta.get("precision"))
        elif prop.get("type") == "array" and isinstance(value, list):
            columns = prop.get("items")
            reduced[key] = [
                reduce_places(row, columns) if isinstance(row, Mapping) else row
                for row in value
            ]
    return reduced


def _rounded(value: float, places: int) -> float:
    # Halves go away from zero, as the frontend's `toFixed` does, worked out in whole
    # numbers because `round` sends them to the even neighbour; never "-0".
    numerator, denominator = value.as_integer_ratio()
    scale: int = 10**places
    whole, rest = divmod(abs(numerator) * scale, denominator)
    whole += 2 * rest >= denominator
    return (-whole if numerator < 0 else whole) / scale
