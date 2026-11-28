"""The shape of a measure: a function over a field of the items a query matches.

A measure is a small JSON object, `{fn, type, key}` or `{fn, origin}` (a `count`
needs no field). Several places keep or accept one (the aggregate endpoint, a
collection's totals, Home's totals, a bundle), so the rules for what a well-formed
one looks like live here, once. Whether its field still exists, and a function
that can read the field's kind, are checked where the measure runs.
"""

from collections.abc import Mapping
from typing import Any, Final

FUNCTIONS: Final[frozenset[str]] = frozenset(
    {"count", "sum", "avg", "min", "max", "distinct"}
)
MEASURE_KEYS: Final[frozenset[str]] = frozenset({"fn", "type", "key", "origin"})
MAX_FIELD_TEXT: Final = 200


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


def measure_shape_problem(raw: object) -> str | None:
    """What is wrong with the shape of a measure, or None when it is well formed."""
    if not isinstance(raw, Mapping):
        return "A measure is an object."
    unknown = set(raw) - MEASURE_KEYS
    if unknown:
        return f"Unknown measure property: {sorted(unknown)[0]}."
    fn = raw.get("fn")
    if fn not in FUNCTIONS:
        return f"`fn` is one of {', '.join(sorted(FUNCTIONS))}."
    problem = field_problem(raw)
    if problem is not None:
        return problem
    if fn != "count" and raw.get("origin") is None and raw.get("key") is None:
        return f"`{fn}` needs a field to read."
    return None
