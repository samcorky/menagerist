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
    if len(shared) > 1 or year is None:
        return None
    named = [c for c in candidates if fold(c.title) == fold(name)]
    if len(named) != 1:
        return None
    says_year = any(year in line for line in (named[0].title, *named[0].details))
    return named[0] if says_year else None
