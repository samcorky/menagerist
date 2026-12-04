"""Turning a source's value into one a field of a given kind can hold.

A value is converted only when it makes sense for the kind, and what the review shows
as "New" is exactly what is written. `None` means it cannot be converted, so the field
is not offered as a target for it. The converters themselves are the shared kernel's
(`value_converters`), so an import or any other caller uses the same ones.
"""

from enum import StrEnum

from app.shared_kernel.value_conversion import value_converters


class TargetKind(StrEnum):
    """The kinds of field a converted value can be written to."""

    TEXT = "text"
    LONGTEXT = "longtext"
    NUMBER = "number"
    DATE = "date"
    PARTIAL_DATE = "partialdate"
    URL = "url"
    TAGS = "tags"
    ORDERED_LIST = "list"


def convert(value: object, target: TargetKind) -> object | None:
    """Return `value` ready for a field of kind `target`, or `None` if it cannot be."""
    return value_converters.convert(value, target.value)
