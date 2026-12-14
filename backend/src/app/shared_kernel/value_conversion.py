"""Turning a value into one a field of a given kind can hold.

Converters are registered by field kind, so a place that needs to put one value into a
field (enrichment today, anything else later) asks the registry and never has to know
which kinds exist. A kind with options, such as money with a currency, registers its own
converter built with them. A converter returns `None` for a value the kind cannot hold,
and an unregistered kind converts nothing.
"""

import math
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Final

from app.shared_kernel.dates import read_date
from app.shared_kernel.text import fold

MAX_TAGS: Final = 50
MAX_TAG_LENGTH: Final = 64
MAX_ORDERED_ITEMS: Final = 200

_WEB_ADDRESS = re.compile(r"https?://[^\s]+")
# `3:27` or `1:02:03`, as the frontend's duration fields read them.
_CLOCK = re.compile(r"(\d+):([0-5]?\d)(?::([0-5]?\d))?")

type Converter = Callable[[object], object | None]


def _chosen(value: object, options: Sequence[str]) -> list[str]:
    """The options `value`, or the entries of a list, names; each once, in order."""
    named = {fold(option): option for option in options}
    entries = value if isinstance(value, list) else [value]
    found = (named.get(fold(text)) for entry in entries if (text := _words(entry)))
    return list(dict.fromkeys(option for option in found if option is not None))


def to_choice(value: object, options: Sequence[str]) -> str | None:
    """The one option `value` names, ignoring case and accents, or `None`.

    A list that names two options is not one choice.
    """
    chosen = _chosen(value, options)
    return chosen[0] if len(chosen) == 1 else None


def to_choices(value: object, options: Sequence[str]) -> list[str] | None:
    """The options `value` names, or `None`; what names none is left out."""
    return _chosen(value, options)[:MAX_ORDERED_ITEMS] or None


def clock_seconds(text: str) -> int | None:
    """The seconds in `3:27` or `1:02:03`, else `None`."""
    found = _CLOCK.fullmatch(text.strip())
    if found is None:
        return None
    seconds = 0
    for part in found.groups():
        if part is not None:
            seconds = seconds * 60 + int(part)
    return seconds


def clock_time(seconds: int) -> str:
    """Seconds as `3:27`, or `1:02:03` from an hour up."""
    hours, rest = divmod(seconds, 3600)
    minutes, rest = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02}:{rest:02}"
    return f"{minutes}:{rest:02}"


def _row_line(row: Mapping[str, object]) -> str | None:
    """A row with a title as one line ("A1. Title (3:27)"), else `None`."""
    title = row.get("title")
    if not isinstance(title, str) or not title.strip():
        return None
    position, length = row.get("position"), row.get("duration")
    line = f"{position}. {title.strip()}" if position else title.strip()
    return f"{line} ({clock_time(length)})" if isinstance(length, int) else line


def _cell(value: object, column: str, shape: str) -> object | None:
    """One row's value for a column that holds `shape`, a JSON Schema type."""
    if shape == "number":
        return to_number(value) if _is_number(value) else None
    if column == "duration" and isinstance(value, int):
        return clock_time(value)
    return _words(value)


def to_group(value: object, columns: Sequence[str]) -> list[dict[str, object]] | None:
    """Rows for a repeating group from a list of rows, or `None`.

    `columns` are `key:type` for each column the group has. A row keeps what those
    columns can hold, and one with nothing for any of them is left out.
    """
    if not isinstance(value, list):
        return None
    shapes = [column.rsplit(":", 1) for column in columns]
    rows = []
    for entry in value:
        if not isinstance(entry, Mapping):
            continue
        cells = {key: _cell(entry.get(key), key, shape) for key, shape in shapes}
        if row := {key: cell for key, cell in cells.items() if cell is not None}:
            rows.append(row)
    return rows[:MAX_ORDERED_ITEMS] or None


class ConverterRegistry:
    """The converters by field kind."""

    def __init__(self) -> None:
        self._converters: dict[str, Converter] = {}

    def register(self, kind: str, converter: Converter) -> None:
        """Add the converter for `kind`; two for one kind is a wiring mistake.

        Raises:
            ValueError: If `kind` already has one.
        """
        if kind in self._converters:
            msg = f"There is already a converter for '{kind}'."
            raise ValueError(msg)
        self._converters[kind] = converter

    def kinds(self) -> frozenset[str]:
        """Return the kinds that have a converter."""
        return frozenset(self._converters)

    def convert(self, value: object, kind: str) -> object | None:
        """Return `value` ready for a field of `kind`, or `None` if it cannot be."""
        converter = self._converters.get(kind)
        return None if converter is None else converter(value)


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def to_number(value: object) -> int | float | None:
    """The value as a number, a whole float as an int, or `None`."""
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return int(value) if value.is_integer() else value
    return value


def _degrees(value: object, limit: int) -> float | None:
    number = to_number(value) if _is_number(value) else None
    return None if number is None or not -limit <= number <= limit else number


def to_location(value: object) -> dict[str, object] | None:
    """A place with its point, as a location field holds it, else `None`.

    Only a source or a lookup gives one: words alone are never turned into a point.
    """
    if not isinstance(value, Mapping):
        return None
    lat = _degrees(value.get("lat"), 90)
    lon = _degrees(value.get("lon"), 180)
    if lat is None or lon is None:
        return None
    place: dict[str, object] = {"lat": lat, "lon": lon, "source": "lookup"}
    if label := _words(value.get("label")):
        place["label"] = label
    return place


def _words(value: object) -> str | None:
    """One value as text, or `None` if it has none.

    A place is its name, and a row with a title (a track) is its line.
    """
    if isinstance(value, Mapping):
        value = value.get("label") or _row_line(value)
    if isinstance(value, str):
        return value.strip() or None
    if _is_number(value):
        return str(to_number(value))
    return None


def to_text(value: object) -> str | None:
    """A string, a number as digits or a list joined with commas, else `None`."""
    if isinstance(value, list):
        parts = [_words(item) for item in value]
        joined = ", ".join(part for part in parts if part)
        return joined or None
    return _words(value)


def to_partial_date(value: object) -> str | None:
    """As much of a date as is written (`1964`, `1964-09`, `1964-09-02`), or `None`."""
    text = _words(value)
    parts = None if text is None else read_date(text)
    return None if parts is None else parts.iso()


def to_date(value: object) -> str | None:
    """A whole date as `YYYY-MM-DD`, else `None`; a missing day is never made up."""
    text = _words(value)
    parts = None if text is None else read_date(text)
    return None if parts is None or parts.day is None else parts.iso()


def to_web_address(value: object) -> str | None:
    """An http or https address, else `None`."""
    if isinstance(value, str) and _WEB_ADDRESS.fullmatch(value):
        return value
    return None


def _strings(value: object, *, cap: int, length: int | None = None) -> list[str] | None:
    """A list of non-blank strings, cut to `cap` items, or `None`."""
    if not isinstance(value, list):
        return None
    kept = [item.strip() for item in value if isinstance(item, str) and item.strip()]
    if not kept:
        return None
    if length is not None:
        kept = [item[:length] for item in kept]
    return kept[:cap]


def to_tags(value: object) -> list[str] | None:
    """A list of strings, tidied and capped in number and length, else `None`."""
    return _strings(value, cap=MAX_TAGS, length=MAX_TAG_LENGTH)


def to_ordered_list(value: object) -> list[str] | None:
    """A list of strings, capped in number, else `None`. A row becomes its line."""
    if isinstance(value, list):
        value = [_row_line(v) if isinstance(v, Mapping) else v for v in value]
    return _strings(value, cap=MAX_ORDERED_ITEMS)


def default_converters() -> ConverterRegistry:
    """Return a registry with the converters for the built-in field kinds."""
    registry = ConverterRegistry()
    registry.register("text", to_text)
    registry.register("longtext", to_text)
    registry.register("number", to_number)
    registry.register("date", to_date)
    registry.register("partialdate", to_partial_date)
    registry.register("url", to_web_address)
    registry.register("tags", to_tags)
    registry.register("list", to_ordered_list)
    registry.register("location", to_location)
    return registry


# The one registry the application uses; a new kind registers here.
value_converters: Final = default_converters()
