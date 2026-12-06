"""Telling what the item changed from what the source changed.

A field's value was applied once and its digest kept. Comparing the item's value now
and the source's value now with that digest says who moved, without keeping either
value.
"""

from enum import StrEnum

from app.shared_kernel.field_hash import value_hash


class FieldStatus(StrEnum):
    """How an incoming value stands against what the item holds."""

    NEW = "new"
    SAME = "same"
    SOURCE_CHANGED = "source_changed"
    ITEM_EDITED = "item_edited"
    CONFLICT = "conflict"


def is_empty(value: object) -> bool:
    """Whether `value` holds nothing: unset, blank text, or an empty list or object."""
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, list | dict):
        return len(value) == 0
    return False


def compare(current: object, last_applied: str | None, incoming: object) -> FieldStatus:
    """Return how `incoming` stands against the item's `current` value.

    `last_applied` is the digest kept when a value was last applied, or `None` if none
    was. An empty current value is always `NEW`. An equal one needs no change, even
    if it was typed by hand. Otherwise the digest says which side moved since; with
    no digest, a differing value is a conflict so the person's own is not overwritten.
    """
    if is_empty(current):
        return FieldStatus.NEW
    current_hash = value_hash(current)
    incoming_hash = value_hash(incoming)
    if current_hash == incoming_hash:
        return FieldStatus.SAME
    if last_applied is None:
        return FieldStatus.CONFLICT
    if current_hash == last_applied:
        return FieldStatus.SOURCE_CHANGED
    if incoming_hash == last_applied:
        return FieldStatus.ITEM_EDITED
    return FieldStatus.CONFLICT
