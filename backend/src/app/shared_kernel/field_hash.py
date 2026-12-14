"""A stable digest of a value, so a value can be recognised later without keeping it."""

import hashlib
import json
import math
from typing import Any


def _canonical(value: Any) -> Any:  # noqa: ANN401
    """The value with whole floats as ints, so 412.0 and 412 are the same number."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    if isinstance(value, dict):
        # A place's outline is drawn detail: the same place with one is unchanged.
        drawn = "area" if "lat" in value and "lon" in value else None
        return {k: _canonical(item) for k, item in value.items() if k != drawn}
    return value


def value_hash(value: object) -> str:
    """Return the hex SHA-256 of `value` as canonical JSON.

    Equal values give equal digests whatever a dictionary's key order, and a list's
    order counts. A value that cannot be stored as JSON is refused.

    Raises:
        TypeError: If `value` is not plain data.
    """
    text = json.dumps(
        _canonical(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(text.encode()).hexdigest()
