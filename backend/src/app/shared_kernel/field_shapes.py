"""The shape a field gets when something other than the field editor defines it.

An import keeping a column, and an enrichment adding a field to an item, both write
definitions the frontend's editor has to read as its own. The editor's shapes are
pinned against these by `shared/contracts/new-field-schemas.json`.
"""

import copy
import re
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from collections.abc import Mapping

# `YYYY`, `YYYY-MM` or `YYYY-MM-DD`: the rule the editor's date-in-parts field writes.
PARTIAL_DATE_PATTERN: Final = (
    "^[0-9]{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12][0-9]|3[01]))?)?$"
)
# Each kind's JSON Schema, as the editor writes it.
SHAPES: Final[Mapping[str, Mapping[str, Any]]] = {
    "text": {"type": "string"},
    "longtext": {"type": "string"},
    "number": {"type": "number"},
    "boolean": {"type": "boolean"},
    "date": {"type": "string", "format": "date"},
    "partialdate": {"type": "string", "pattern": PARTIAL_DATE_PATTERN},
    "url": {"type": "string", "format": "uri"},
    "list": {"type": "array", "items": {"type": "string"}},
    "choice": {"type": "string"},
    "location": {
        "type": "object",
        "properties": {
            "lat": {
                "title": "Latitude",
                "type": "number",
                "minimum": -90,
                "maximum": 90,
            },
            "lon": {
                "title": "Longitude",
                "type": "number",
                "minimum": -180,
                "maximum": 180,
            },
            "label": {"title": "Place", "type": "string"},
            "source": {
                "title": "Source",
                "type": "string",
                "enum": ["typed", "device", "lookup", "photo"],
            },
            "accuracy_m": {
                "title": "Accuracy in metres",
                "type": "number",
                "minimum": 0,
            },
        },
        "required": ["lat", "lon"],
    },
}
# What the frontend's field keys look like; `__proto__` and `constructor` would be
# found on every object there.
_KEY: Final = re.compile(r"[a-z0-9_]{1,64}")
_RESERVED_KEYS: Final = frozenset({"__proto__", "constructor"})


def is_usable_key(key: str) -> bool:
    """Whether the frontend can use `key`: lowercase letters, digits and `_`."""
    return _KEY.fullmatch(key) is not None and key not in _RESERVED_KEYS


def property_for(kind: str, title: str) -> dict[str, Any]:
    """Return the JSON Schema property of a field of `kind` called `title`.

    Raises:
        KeyError: If there is no shape for `kind`.
    """
    shape = copy.deepcopy(dict(SHAPES[kind]))
    return {"title": title, **shape, "x-menagerist": {"kind": kind}}
