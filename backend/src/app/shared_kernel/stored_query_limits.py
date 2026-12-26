"""What a search a person keeps may hold, whichever module keeps it."""

import json
import math
from collections.abc import Mapping
from typing import Any, Final

# A valid query nests at most 12 levels: four groups, their child lists, a
# condition, its value list and a money operand.
MAX_DEPTH: Final = 12
MAX_BYTES: Final = 32 * 1024


def value_problem(value: object, noun: str) -> str | None:
    """Say why a value, such as a name, could not be stored; not what is in it."""
    if isinstance(value, float) and not math.isfinite(value):
        return f"{noun} cannot hold NaN or infinity."
    if isinstance(value, str):
        if "\x00" in value:
            return f"{noun} cannot contain NUL characters."
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return f"{noun} must be valid Unicode text."
    return None


def stored_query_problem(
    query: Mapping[str, Any], *, noun: str = "A definition"
) -> str | None:
    """Say why `query` could not be stored or returned safely, or `None` if it can.

    Runs before the query is parsed, so a hostile body never reaches the parser or
    the database. It bounds nesting, size and text encoding only: no more than
    `MAX_DEPTH` levels and `MAX_BYTES` as JSON, no NUL character, no text that is not
    valid UTF-8 and no number that is not finite.
    """
    # Iterative, so a deeply nested body cannot exhaust the interpreter stack.
    stack: list[tuple[object, int]] = [(query, 1)]
    while stack:
        node, depth = stack.pop()
        problem = value_problem(node, noun)
        if problem is not None:
            return problem
        if isinstance(node, Mapping | list):
            if depth > MAX_DEPTH:
                return f"{noun} can nest up to {MAX_DEPTH} levels deep."
            children = (
                [part for pair in node.items() for part in pair]
                if isinstance(node, Mapping)
                else node
            )
            stack.extend((child, depth + 1) for child in children)
    size = len(json.dumps(query, ensure_ascii=False).encode("utf-8"))
    if size > MAX_BYTES:
        return f"{noun} can be up to {MAX_BYTES // 1024} KiB."
    return None
