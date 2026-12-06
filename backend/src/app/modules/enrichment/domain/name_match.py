"""Telling which search result, if any, is surely the item.

A name alone is not enough: one result can still be the wrong thing. A result is
certain when another source's record the item is matched to shares an id with it, or
when it is the only one with the item's name and says the item's year. Plain
functions with no I/O.
"""

import re
from typing import TYPE_CHECKING, Any, Final

from app.modules.enrichment.domain.conversion import TargetKind
from app.shared_kernel.text import fold

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from app.modules.enrichment.domain.provider import Candidate
    from app.modules.enrichment.domain.review import FieldInfo

_YEAR: Final = re.compile(r"(?<!\d)(1[0-9]{3}|20[0-9]{2})(?!\d)")


def year_of(
    attributes: Mapping[str, Any], fields: Mapping[str, FieldInfo]
) -> str | None:
    """The first year a date field of the item holds, or None if it has none."""
    for key, info in fields.items():
        value = attributes.get(key)
        if info.kind is TargetKind.PARTIAL_DATE and isinstance(value, str | int):
            found = _YEAR.search(str(value))
            if found:
                return found.group(1)
    return None


def certain_by_name(
    candidates: Sequence[Candidate],
    name: str,
    year: str | None,
    known: Collection[str],
) -> Candidate | None:
    """The one result surely the item, or None when a person has to choose."""
    shared = [c for c in candidates if set(known).intersection(c.identifiers)]
    if len(shared) == 1:
        return shared[0]
    if len(shared) > 1:
        return None
    named = [c for c in candidates if fold(c.title) == fold(name)]
    if year is not None:
        # Remakes share a name, so the year chooses. It is told in the first line a
        # source gives, not in a summary that may mention other years.
        named = [c for c in named if any(year in line for line in c.details[:1])]
    return named[0] if len(named) == 1 else None
