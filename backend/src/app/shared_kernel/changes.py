"""Comparing two states of something, for the record of its changes.

`snapshot` takes a flat copy of what a thing holds, and `changes_between` says what
differs between two of them. Each difference holds what the value was (`old`) and
what it became (`new`); a missing `old` means the value was added and a missing `new`
that it was removed, which keeps both apart from a null.
"""

import copy
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

type Values = Mapping[str, Any]
type Changes = dict[str, dict[str, Any]]


@dataclass
class Tracked:
    """What a `tracking` block changed; empty until the block has finished."""

    changes: Changes = field(default_factory=dict)


@contextmanager
def tracking(state: Callable[[], Values]) -> Iterator[Tracked]:
    """Compare `state()` before and after a block that changes something.

    A block that raises leaves the changes empty.
    """
    before = state()
    tracked = Tracked()
    yield tracked
    tracked.changes = changes_between(before, state())


def snapshot(fields: Values, **maps: Values) -> dict[str, Any]:
    """A flat copy of `fields`, with one `name.key` entry for each entry of a map.

    A plain field that is empty (`None`, `""`, `[]` or `{}`) is left out, so filling it
    in reads as adding it. A map's entries are all kept: a stored empty value is one.
    """
    values = {
        key: value
        for key, value in fields.items()
        if value is not None and value != "" and value != [] and value != {}
    }
    for name, entries in maps.items():
        values.update({f"{name}.{key}": value for key, value in entries.items()})
    return copy.deepcopy(values)


def changes_between(old: Values, new: Values) -> Changes:
    """The values that differ between two snapshots, in the order first seen.

    Lists and objects are compared and kept whole.
    """
    changes: Changes = {}
    for key in {**old, **new}:
        if key in old and key in new and _same(old[key], new[key]):
            continue
        change: dict[str, Any] = {}
        if key in old:
            change["old"] = old[key]
        if key in new:
            change["new"] = new[key]
        changes[key] = change
    return changes


def _same(old: object, new: object) -> bool:
    """Equal and of one type all the way down, so `True` and `1` differ."""
    if type(old) is not type(new):
        return False
    if isinstance(old, dict) and isinstance(new, dict):
        return old.keys() == new.keys() and all(_same(old[k], new[k]) for k in old)
    if isinstance(old, list | tuple) and isinstance(new, list | tuple):
        return len(old) == len(new) and all(map(_same, old, new, strict=True))
    return old == new
