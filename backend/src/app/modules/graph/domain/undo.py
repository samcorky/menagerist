"""Working out what of an earlier change can be put back, and what cannot.

An undo is a new change, so it must not overwrite anything done since. A field is
put back only while it still holds what that entry made it; anything else is left
alone and reported.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from app.shared_kernel.undo import (
    REMOVE,
    Skipped,
    SkipReason,
    UndoPlan,
    plan_undo as plan,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping

    from app.shared_kernel.changes import Changes

# The planning itself is the shared kernel's; the graph's callers import it from here.
__all__ = [
    "ITEM_FIELDS",
    "REMOVE",
    "FileUndone",
    "SkipReason",
    "Skipped",
    "UndoPlan",
    "can_set",
    "can_set_connection",
    "can_set_edge_type",
    "can_set_node_type",
    "plan_undo",
]

# Fields an item's history holds that can be set again; `attributes.<key>` as well.
ITEM_FIELDS: Final = frozenset({"name", "type", "description", "tags", "extra_schema"})


@dataclass(frozen=True, kw_only=True)
class FileUndone:
    """What undoing a change to a file, or to an item's match to a source, did.

    A whole addition or removal reversed, or named fields put back, and what was left
    alone.
    """

    reversed: bool = False
    restored: tuple[str, ...] = ()
    skipped: tuple[Skipped, ...] = ()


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
    """Plan putting back each change that still stands; see the shared kernel's."""
    return plan(changes, current, fields, settable=settable)
