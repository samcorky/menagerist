"""Reading the statements in a Wikidata record, and nothing else.

A record's claims are deeply nested and any part may be missing or of another shape, so
each reader here gives an empty answer for anything unexpected.
"""

import re
from typing import Any, Final

type Entity = dict[str, Any]

ITEM_ID: Final = re.compile(r"Q[1-9][0-9]{0,11}")
MAX_ENTRIES: Final = 20
_EARTH: Final = "Q2"
# A claim's date: a signed year, then month and day (zeroes where not known).
_TIME: Final = re.compile(r"\+([0-9]{4})-([0-9]{2})-([0-9]{2})T")
_DAY: Final = 11
_MONTH: Final = 10
_YEAR: Final = 9
_AMOUNT: Final = re.compile(r"\+?([0-9]{1,9})")


def mapping(value: object) -> dict[str, Any]:
    """`value` if it is an object, else an empty one."""
    return value if isinstance(value, dict) else {}


def as_list(value: object) -> list[Any]:
    """`value` if it is a list, else an empty one."""
    return value if isinstance(value, list) else []


def values(entity: Entity, prop: str) -> list[Any]:
    """The values stated for `prop`: preferred ones if any, never a withdrawn one."""
    claims = [mapping(c) for c in as_list(mapping(entity.get("claims")).get(prop))]
    stated = [c for c in claims if c.get("rank") != "deprecated"]
    preferred = [c for c in stated if c.get("rank") == "preferred"]
    found = (
        mapping(mapping(c.get("mainsnak")).get("datavalue")).get("value")
        for c in preferred or stated
    )
    return [value for value in found if value is not None]


def strings(entity: Entity, prop: str) -> list[str]:
    """The text values stated for `prop`, such as ids at other databases."""
    return [v for v in values(entity, prop) if isinstance(v, str) and v]


def references(entity: Entity, prop: str) -> list[str]:
    """The ids of the records `prop` names."""
    ids = (mapping(v).get("id") for v in values(entity, prop))
    return [i for i in ids if isinstance(i, str) and ITEM_ID.fullmatch(i)]


def present(entity: Entity, prop: str) -> list[str]:
    """The records `prop` names now: those with no end date stated."""
    stated = as_list(mapping(entity.get("claims")).get(prop))
    current = [c for c in stated if "P582" not in mapping(mapping(c).get("qualifiers"))]
    return references({"claims": {prop: current}}, prop)


def dates(entity: Entity, prop: str) -> list[str]:
    """Each date stated, as precisely as stated: a day, a month or a year."""
    found = []
    for value in values(entity, prop):
        stated = mapping(value)
        match = _TIME.match(str(stated.get("time")))
        precision = stated.get("precision")
        if not match or not isinstance(precision, int) or precision < _YEAR:
            continue
        year, month, day = match.groups()
        if precision >= _DAY:
            found.append(f"{year}-{month}-{day}")
        else:
            found.append(f"{year}-{month}" if precision == _MONTH else year)
    return found


def date(entity: Entity, prop: str) -> str | None:
    """The first date stated, or None."""
    return next(iter(dates(entity, prop)), None)


def earliest(entity: Entity, prop: str) -> str | None:
    """The first of several dates, such as releases, as precisely as it is known."""
    found = dates(entity, prop)
    if not found:
        return None
    year = min(value[:4] for value in found)
    within = [value for value in found if value.startswith(year)]
    longest = max(map(len, within))
    return min(value for value in within if len(value) == longest)


def amount(entity: Entity, prop: str, *, unit: str = "1") -> int | None:
    """The whole number stated in `unit` (a bare count by default), or None."""
    for value in values(entity, prop):
        stated = mapping(value)
        match = _AMOUNT.fullmatch(str(stated.get("amount")))
        if match and str(stated.get("unit")).rsplit("/", 1)[-1] == unit:
            return int(match.group(1))
    return None


def coordinates(entity: Entity, prop: str = "P625") -> tuple[float, float] | None:
    """The latitude and longitude stated for a place on Earth, or None."""
    for value in values(entity, prop):
        stated = mapping(value)
        lat, lon = stated.get("latitude"), stated.get("longitude")
        if (
            str(stated.get("globe")).rsplit("/", 1)[-1] == _EARTH
            and isinstance(lat, int | float)
            and isinstance(lon, int | float)
            and -90 <= lat <= 90
            and -180 <= lon <= 180
        ):
            return round(lat, 6), round(lon, 6)
    return None


def monolingual(entity: Entity, prop: str) -> str | None:
    """The words of a statement written in one language, such as an original title."""
    words = (mapping(v).get("text") for v in values(entity, prop))
    return next((w for w in words if isinstance(w, str) and w), None)


def text(entity: Entity, part: str) -> str | None:
    """The English words of `part`, such as `descriptions`, or None."""
    value = mapping(mapping(entity.get(part)).get("en")).get("value")
    return value if isinstance(value, str) and value else None


def label(entity: Entity) -> str | None:
    """The record's name, or None."""
    return text(entity, "labels")


def aliases(entity: Entity) -> list[str]:
    """Other names the record goes by."""
    entries = as_list(mapping(entity.get("aliases")).get("en"))
    found = (mapping(entry).get("value") for entry in entries)
    return [v for v in found if isinstance(v, str) and v][:MAX_ENTRIES]
