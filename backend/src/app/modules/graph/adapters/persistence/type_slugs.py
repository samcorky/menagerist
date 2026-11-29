"""Reading the `type` filter of a node list: one type, or a type and its subtypes."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection


def slugs(type_filter: str | Collection[str]) -> tuple[str, ...]:
    """The item type slugs a `type` filter keeps."""
    return (type_filter,) if isinstance(type_filter, str) else tuple(type_filter)
