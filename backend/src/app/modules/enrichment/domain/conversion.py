"""Turning a source's value into one a field of a given kind can hold.

A value is converted only when it makes sense for the kind, and what the review shows
as "New" is exactly what is written. `None` means it cannot be converted, so the field
is not offered as a target for it. The converters themselves are the shared kernel's
(`value_converters`), so an import or any other caller uses the same ones.
"""

from enum import StrEnum
from typing import TYPE_CHECKING, Final

from app.modules.enrichment.domain.places import needs_lookup
from app.shared_kernel.value_conversion import (
    to_choice,
    to_choices,
    to_group,
    value_converters,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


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
    CHOICE = "choice"
    MULTI_CHOICE = "multichoice"
    LOCATION = "location"
    GROUP = "group"


# Kinds that hold only what the field offers.
CHOICE_KINDS: Final = frozenset({TargetKind.CHOICE, TargetKind.MULTI_CHOICE})
# Kinds that cannot be written without knowing what the field offers.
OFFERING_KINDS: Final = CHOICE_KINDS | {TargetKind.GROUP}


def convert(
    value: object, target: TargetKind, options: Sequence[str] = ()
) -> object | None:
    """Return `value` ready for a field of kind `target`, or `None` if it cannot be.

    `options` are what a choice field offers, or a group's columns as `key:type`; such
    a field takes nothing else.
    """
    if target is TargetKind.CHOICE:
        return to_choice(value, options)
    if target is TargetKind.MULTI_CHOICE:
        return to_choices(value, options)
    if target is TargetKind.GROUP:
        return to_group(value, options)
    return value_converters.convert(value, target.value)


def fits(value: object, kind: TargetKind, options: Sequence[str] = ()) -> bool:
    """Whether a field of `kind` is one `value` can go to.

    A place known only by name fits a location field, though it is written only once
    the person has picked a match for it.
    """
    return convert(value, kind, options) is not None or (
        kind is TargetKind.LOCATION and needs_lookup(value)
    )
