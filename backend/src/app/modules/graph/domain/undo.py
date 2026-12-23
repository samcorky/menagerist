"""Working out what of an earlier change can be put back, and what cannot.

An undo is a new change, so it must not overwrite anything done since. A field is
put back only while it still holds what that entry made it; anything else is left
alone and reported.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final

from app.shared_kernel.changes import changes_between

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping

    from app.shared_kernel.changes import Changes

# A field that is to be removed, since an old value of `None` is a value.
REMOVE: Final = object()

# Fields an item's history holds that can be set again; `attributes.<key>` as well.
ITEM_FIELDS: Final = frozenset({"name", "type", "description", "tags", "extra_schema"})


class SkipReason(StrEnum):
    """Why a field was left as it is."""

    CHANGED_SINCE = "changed_since"
    NOT_UNDOABLE = "not_undoable"
    NOT_ALLOWED = "not_allowed"


@dataclass(frozen=True, kw_only=True)
class Skipped:
    """A field left alone, and why."""

    field: str
    reason: SkipReason


@dataclass(frozen=True, kw_only=True)
class FileUndone:
    """What undoing a change to a file did.

    A whole addition or removal reversed, or named fields put back, and what was left
    alone.
    """

    reversed: bool = False
    restored: tuple[str, ...] = ()
    skipped: tuple[Skipped, ...] = ()


@dataclass(frozen=True, kw_only=True)
class UndoPlan:
    """The fields to put back (`REMOVE` for one to take away) and those left alone."""

    restore: dict[str, Any]
    skipped: tuple[Skipped, ...]


def can_set(field: str) -> bool:
    """Whether an item field named in history can be put back."""
    return field in ITEM_FIELDS or field.startswith("attributes.")


_NODE_TYPE_FIELDS: Final = frozenset({"label", "description", "icon", "colour"})
_EDGE_TYPE_FIELDS: Final = frozenset(
    {
        "label",
        "reverse_label",
        "description",
        "directional",
        "holder",
        "source_types",
        "target_types",
    }
)


def _type_field(field: str) -> bool:
    return field == "required" or field.startswith("fields.")


def can_set_node_type(field: str) -> bool:
    """Whether an item type's field named in history can be put back.

    Its parent is not: moving a type between parents has rules of its own.
    """
    return (
        field in _NODE_TYPE_FIELDS
        or field.startswith("settings.")
        or _type_field(field)
    )


def can_set_edge_type(field: str) -> bool:
    """Whether a connection type's field named in history can be put back.

    Its slug and parent are not: a rename rewrites what names it, and a move has rules.
    """
    return field in _EDGE_TYPE_FIELDS or _type_field(field)


def can_set_connection(field: str) -> bool:
    """Whether a connection field named in history can be put back."""
    return field.startswith("attributes.")


def plan_undo(
    changes: Changes,
    current: Mapping[str, Any],
    fields: Collection[str] | None = None,
    *,
    settable: Callable[[str], bool] = can_set,
) -> UndoPlan:
    """Plan putting back each change in `changes` that still stands.

    `current` is what the thing holds now, as a snapshot. `fields` narrows it to some
    of the entry's fields; a name the entry did not change is ignored.
    """
    restore: dict[str, Any] = {}
    skipped: list[Skipped] = []
    for key, change in changes.items():
        if fields is not None and key not in fields:
            continue
        if not settable(key) or (key == "extra_schema" and "old" not in change):
            skipped.append(Skipped(field=key, reason=SkipReason.NOT_UNDOABLE))
        elif not _holds(current, key, change):
            skipped.append(Skipped(field=key, reason=SkipReason.CHANGED_SINCE))
        else:
            restore[key] = change.get("old", REMOVE)
    return UndoPlan(restore=restore, skipped=tuple(skipped))


def _holds(current: Mapping[str, Any], key: str, change: dict[str, Any]) -> bool:
    """Whether the field is still as the change left it."""
    now = {key: current[key]} if key in current else {}
    left = {key: change["new"]} if "new" in change else {}
    return not changes_between(left, now)
