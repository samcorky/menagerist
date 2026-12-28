"""Telling which search result, if any, is surely the item.

A name alone is not enough: one result can still be the wrong thing, such as a
different person of the same name. A result is certain when another source's record
the item is matched to shares an id with it, or when it is the only one with the
item's name and says the item's year. A result that states an id which contradicts
one the item holds is never certain. Anything less is left for a person to choose.

Sources can also agree among themselves (#1782): when two or more each find exactly
one result, named exactly as the item, and those results share an id, they agree on
who this is.

Plain functions with no I/O.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.provider import Candidate
from app.shared_kernel.text import fold

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from app.modules.enrichment.domain.review import FieldInfo

_YEAR: Final = re.compile(r"(?<!\d)(1[0-9]{3}|20[0-9]{2})(?!\d)")
_PUNCTUATION: Final = re.compile(r"[^\w\s]|_")
# How a collector knows each scheme of shared id; any other is shown in capitals.
_SCHEMES: Final = {
    "imdb": "IMDb",
    "isbn": "ISBN",
    "isni": "ISNI",
    "musicbrainz": "MusicBrainz",
    "viaf": "VIAF",
    "wikidata": "Wikidata",
}


@dataclass(frozen=True, kw_only=True)
class Agreement:
    """The one result at each source that agrees, and an id they share."""

    candidates: Mapping[str, Candidate]
    identifier: str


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
    candidates = [c for c in candidates if not contradicts(c, known)]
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


def contradicts(candidate: Candidate, known: Collection[str]) -> bool:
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


def id_words(identifier: str) -> str:
    """An id such as ``imdb:nm1`` as a collector reads it: ``IMDb nm1``."""
    scheme, _, value = identifier.partition(":")
    return f"{_SCHEMES.get(scheme, scheme.upper())} {value}".strip()


def agree_words(sources: Sequence[str], identifier: str) -> str:
    """Why sources agree, as a collector reads it: ``TMDB agrees: IMDb nm1``."""
    who = (
        sources[-1]
        if len(sources) == 1
        else f"{', '.join(sources[:-1])} and {sources[-1]}"
    )
    verb = "agrees" if len(sources) == 1 else "agree"
    return f"{who} {verb}: {id_words(identifier)}"


def same_name(title: str, name: str) -> bool:
    """Whether a result is named as the item, ignoring case, accents and punctuation."""
    return _plain(title) == _plain(name) != ""


def _plain(text: str) -> str:
    return " ".join(_PUNCTUATION.sub(" ", fold(text)).split())


def agreeing(name: str, found: Mapping[str, Sequence[Candidate]]) -> Agreement | None:
    """The results two or more sources agree are the item, or None.

    `found` holds what each source's search gave, records ruled out already left
    out. A source counts only if it found exactly one result, named as the item.
    Results sharing an id are joined; they agree only if all that are joined form
    one group, so two pairs naming two different people agree on nothing, and only
    if no two of them state different ids in the same scheme.
    """
    singles = {
        source: results[0]
        for source, results in found.items()
        if len(results) == 1 and same_name(results[0].title, name)
    }
    holders: dict[str, set[str]] = {}
    for source, candidate in singles.items():
        for identifier in candidate.identifiers:
            holders.setdefault(identifier, set()).add(source)
    groups = _groups(holders.values())
    if len(groups) != 1:
        return None
    [group] = groups
    chosen = {source: singles[source] for source in sorted(group)}
    if any(
        contradicts(candidate, result.identifiers)
        for source, candidate in chosen.items()
        for other, result in chosen.items()
        if other != source
    ):
        return None
    shared = sorted(i for i, sources in holders.items() if len(sources & group) > 1)
    return Agreement(candidates=chosen, identifier=shared[0])


def _groups(holders: Iterable[set[str]]) -> list[set[str]]:
    """The sources joined by ids two or more of them hold, each group once."""
    groups: list[set[str]] = []
    for sources in holders:
        if len(sources) < 2:
            continue
        joined = [group for group in groups if group & sources]
        merged = set(sources).union(*joined)
        groups = [group for group in groups if group not in joined] + [merged]
    return groups


def concurring(
    found: Mapping[str, Sequence[Candidate]],
) -> dict[tuple[str, str], tuple[tuple[str, ...], str]]:
    """The records at one source that share an id with a record at another.

    Keyed by source and record; each gives the other sources, in the order found, and
    the first id they share. Two records that contradict each other in a scheme do
    not concur, whatever else they share. Nothing is linked by this: it only says
    which possible matches other sources back.
    """
    records = [
        (source, candidate)
        for source, candidates in found.items()
        for candidate in candidates
    ]
    backed: dict[tuple[str, str], tuple[tuple[str, ...], str]] = {}
    for source, candidate in records:
        others: list[str] = []
        shared: set[str] = set()
        for other, record in records:
            common = set(candidate.identifiers) & set(record.identifiers)
            if (
                other == source
                or not common
                or contradicts(record, candidate.identifiers)
            ):
                continue
            if other not in others:
                others.append(other)
            shared |= common
        if others:
            backed[source, candidate.external_id] = (tuple(others), min(shared))
    return backed
