"""Turning a source's value into one a field of a given kind can hold.

A value is converted only when it makes sense for the kind, and what the review shows
as "New" is exactly what is written. `None` means it cannot be converted, so the field
is not offered as a target for it.
"""

import math
import re
from enum import StrEnum
from typing import Final

MAX_TAGS: Final = 50
MAX_TAG_LENGTH: Final = 64
MAX_ORDERED_ITEMS: Final = 200

_YEAR = re.compile(r"[0-9]{4}")
_WEB_ADDRESS = re.compile(r"https?://[^\s]+")


class TargetKind(StrEnum):
    """The kinds of field a converted value can be written to."""

    TEXT = "text"
    LONGTEXT = "longtext"
    NUMBER = "number"
    PARTIAL_DATE = "partialdate"
    URL = "url"
    TAGS = "tags"
    ORDERED_LIST = "list"


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _number(value: object) -> int | float | None:
    """The value as a number, a whole float as an int, or `None`."""
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            return None
    if not _is_number(value):
        return None
    assert isinstance(value, int | float)
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return int(value) if value.is_integer() else value
    return value


def _words(value: object) -> str | None:
    """One value as text, or `None` if it has none."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        return value.strip() or None
    if _is_number(value):
        return str(_number(value))
    return None


def _text(value: object) -> str | None:
    if isinstance(value, list):
        parts = [_words(item) for item in value]
        joined = ", ".join(part for part in parts if part)
        return joined or None
    return _words(value)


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


def convert(value: object, target: TargetKind) -> object | None:
    """Return `value` ready for a field of kind `target`, or `None` if it cannot be."""
    match target:
        case TargetKind.TEXT | TargetKind.LONGTEXT:
            return _text(value)
        case TargetKind.NUMBER:
            return _number(value)
        case TargetKind.PARTIAL_DATE:
            year = _words(value)
            return year if year and _YEAR.fullmatch(year) else None
        case TargetKind.URL:
            return (
                value
                if isinstance(value, str) and _WEB_ADDRESS.fullmatch(value)
                else None
            )
        case TargetKind.TAGS:
            return _strings(value, cap=MAX_TAGS, length=MAX_TAG_LENGTH)
        case TargetKind.ORDERED_LIST:
            return _strings(value, cap=MAX_ORDERED_ITEMS)
