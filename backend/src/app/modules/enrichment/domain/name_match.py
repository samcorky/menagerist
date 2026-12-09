"""Telling which search result, if any, is surely the item.

A name alone is not enough: one result can still be the wrong thing, such as a
different person of the same name. A result is certain when another source's record
the item is matched to shares an id with it, or when it is the only one with the
item's name and says the item's year. A result that states an id which contradicts
one the item holds is never certain. Anything less is left for a person to choose.
Plain functions with no I/O.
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
    candidates = [c for c in candidates if not _contradicts(c, known)]
    shared = [c for c in candidates if set(known).intersection(c.identifiers)]
    if len(shared) == 1:
        return shared[0]
    if len(shared) > 1:
        return None
    if year is None:
        # The name is all there is, and namesakes are common.
        return None
    named = [c for c in candidates if fold(c.title) == fold(name)]
    # Remakes share a name, so the year chooses. It is told in the first line a
    # source gives, not in a summary that may mention other years.
    named = [c for c in named if any(year in line for line in c.details[:1])]
    return named[0] if len(named) == 1 else None


def _contradicts(candidate: Candidate, known: Collection[str]) -> bool:
    """Whether the result states an id in a scheme the item has, but a different one."""
    held = _by_scheme(known)
    stated = _by_scheme(candidate.identifiers)
    return any(
        held[scheme].isdisjoint(values)
        for scheme, values in stated.items()
        if scheme in held
    )


def _by_scheme(identifiers: Collection[str]) -> dict[str, set[str]]:
    """Ids such as ``imdb:tt1`` grouped by what comes before the colon."""
    grouped: dict[str, set[str]] = {}
    for identifier in identifiers:
        scheme, _, value = identifier.partition(":")
        grouped.setdefault(scheme, set()).add(value)
    return grouped
