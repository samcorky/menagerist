"""The shape of a measure: a function over a field of the items a query matches.

A measure is a small JSON object, `{fn, type, key}` or `{fn, origin}` (a `count`
needs no field). Several places keep or accept one (the aggregate endpoint, a
collection's totals, Home's totals, a bundle), so the rules for what a well-formed
one looks like live here, once. Whether its field still exists, and a function
that can read the field's kind, are checked where the measure runs.

A total that is kept (a collection's, Home's, a bundle's) may also say `by`: split
the figure by item type, by tag or (for connections) by connection type. That is a
choice about how to show it, so the aggregate endpoint, which takes its grouping for
the whole request, does not accept it.
"""

from collections.abc import Mapping, Sequence
from typing import Any, Final

from app.shared_kernel.place_parts import PLACE_PARTS

FUNCTIONS: Final[frozenset[str]] = frozenset(
    {"count", "missing", "sum", "avg", "min", "max", "distinct"}
)
MEASURE_KEYS: Final[frozenset[str]] = frozenset({"fn", "type", "key", "origin", "on"})
# What a kept total may be split by; the aggregate endpoint groups by more. A part of
# an address splits by that part of a location field: `of`, or the measured field.
SPLITS: Final[frozenset[str]] = frozenset({"type", "tag", "connection", *PLACE_PARTS})
STORED_MEASURE_KEYS: Final[frozenset[str]] = MEASURE_KEYS | {"by", "of"}
_PLACE_KEYS: Final[frozenset[str]] = frozenset({"type", "key", "origin"})
MAX_FIELD_TEXT: Final = 200
# What a measure reads: the items a query matches (the default), or the connections
# that touch them, each counted once whichever end matched. A connection measure
# names a connection type's field in `type` and `key`.
CONNECTIONS: Final = "connections"


def _text_problem(raw: Mapping[str, Any], name: str) -> str | None:
    value = raw.get(name)
    if value is None:
        return None
    if (
        not isinstance(value, str)
        or not value
        or len(value) > MAX_FIELD_TEXT
        or "\x00" in value
    ):
        return f"`{name}` must be a non-empty string."
    return None


def field_problem(raw: Mapping[str, Any]) -> str | None:
    """What is wrong with the `type`, `key` and `origin` of a measure, or None.

    A field is a type's (`type` and `key` together) or a saved field's (`origin`),
    never both and never half of either. No field at all is fine here.
    """
    for name in ("type", "key", "origin"):
        problem = _text_problem(raw, name)
        if problem is not None:
            return problem
    has_type, has_key = raw.get("type") is not None, raw.get("key") is not None
    if raw.get("origin") is not None and (has_type or has_key):
        return (
            "Name a saved field with `origin`, or a type's field with `type` and"
            + " `key`, not both."
        )
    if raw.get("origin") is None and has_type != has_key:
        return "A type's field needs both `type` and `key`."
    return None


def duplicate_measure_problem(measures: Sequence[Mapping[str, Any]]) -> str | None:
    """Why a list of measures repeats one, or None when each is there once.

    Two measures are the same when they have the same function, field and split,
    however their keys are written or whether an unused one is null.
    """
    seen: set[tuple[object, ...]] = set()
    for measure in measures:
        of = measure.get("of") or {}
        key = (
            *(
                measure.get(name)
                for name in ("fn", "type", "key", "origin", "by", "on")
            ),
            *(of.get(name) for name in ("type", "key", "origin")),
        )
        if key in seen:
            return "A measure is listed more than once."
        seen.add(key)
    return None


def _place_problem(raw: Mapping[str, Any]) -> str | None:
    """What is wrong with the field a total is split by a part of, or None."""
    of = raw.get("of")
    by_part = raw.get("by") in PLACE_PARTS
    if of is None:
        if by_part and raw.get("key") is None and raw.get("origin") is None:
            return f"Splitting by {raw['by']} needs a location field in `of`."
        return None
    if not by_part:
        return "`of` goes with a split by country, region or city."
    if not isinstance(of, Mapping) or set(of) - _PLACE_KEYS:
        return "`of` is a field: `type` and `key`, or `origin`."
    if of.get("key") is None and of.get("origin") is None:
        return "`of` is a field: `type` and `key`, or `origin`."
    return field_problem(of)


def _on_problem(on: object, split: object) -> str | None:
    """What is wrong with `on` and the split it comes with, or None."""
    if on is not None and on != CONNECTIONS:
        return f"`on` is {CONNECTIONS}, or left out for items."
    if split is not None and (not isinstance(split, str) or split not in SPLITS):
        return f"`by` is one of {', '.join(sorted(SPLITS))}."
    if split == "connection" and on != CONNECTIONS:
        return "Only a total of connections can be split by connection type."
    return None


def measure_shape_problem(raw: object, *, kept: bool = False) -> str | None:
    """What is wrong with the shape of a measure, or None when it is well formed.

    `kept` is for a total that is stored, which may also say how to split it (`by`).
    """
    if not isinstance(raw, Mapping):
        return "A measure is an object."
    unknown = set(raw) - (STORED_MEASURE_KEYS if kept else MEASURE_KEYS)
    if unknown:
        return f"Unknown measure property: {sorted(unknown)[0]}."
    split = raw.get("by")
    problem = _on_problem(raw.get("on"), split)
    if problem is not None:
        return problem
    problem = _place_problem(raw)
    if problem is not None:
        return problem
    fn = raw.get("fn")
    # A list or object is unhashable: say so before looking it up in a set.
    if not isinstance(fn, str) or fn not in FUNCTIONS:
        return f"`fn` is one of {', '.join(sorted(FUNCTIONS))}."
    problem = field_problem(raw)
    if problem is not None:
        return problem
    if fn != "count" and raw.get("origin") is None and raw.get("key") is None:
        return f"`{fn}` needs a field to read."
    return None
