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
    return {key: _copy(value) for key, value in values.items()}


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


def _copy(value: Any) -> Any:  # noqa: ANN401 - whatever a field holds
    """A deep copy that walks objects and lists without recursing.

    Stored data can be nested deeper than Python's recursion allows.
    """
    holder: list[Any] = [None]
    pending: list[tuple[Any, Any, Any]] = [(value, holder, 0)]
    while pending:
        source, into, key = pending.pop()
        if isinstance(source, dict):
            made: Any = dict.fromkeys(source)
            pending.extend((item, made, name) for name, item in source.items())
        elif isinstance(source, list):
            made = [None] * len(source)
            pending.extend((item, made, index) for index, item in enumerate(source))
        else:
            made = copy.deepcopy(source)
        into[key] = made
    return holder[0]


def _same(old: object, new: object) -> bool:
    """Equal and of one type all the way down, so `True` and `1` differ."""
    pending = [(old, new)]
    while pending:
        before, after = pending.pop()
        if type(before) is not type(after):
            return False
        if isinstance(before, dict) and isinstance(after, dict):
            if before.keys() != after.keys():
                return False
            pending.extend((item, after[name]) for name, item in before.items())
        elif isinstance(before, list | tuple) and isinstance(after, list | tuple):
            if len(before) != len(after):
                return False
            pending.extend(zip(before, after, strict=True))
        elif before != after:
            return False
    return True
