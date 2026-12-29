"""Reading the ids a name search left out, so they can be compared with the item's."""

from dataclasses import replace
from typing import TYPE_CHECKING, Final

from app.modules.enrichment.application.side_by_side import side_by_side
from app.modules.enrichment.domain.errors import (
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.shared_kernel.errors import NotFoundError

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from app.modules.enrichment.domain.provider import Candidate
    from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider

# A search shows the best few; only these are read, to keep the requests few.
MAX_READ: Final = 3


async def with_identifiers(
    provider: EnrichmentProvider,
    kind: str,
    candidates: Sequence[Candidate],
    known: Collection[str],
    *,
    whole: bool = False,
) -> list[Candidate]:
    """The candidates, the best few with the ids their record states.

    A search result often leaves out the ids a record states (TMDB's does), so the
    best few are read, which the sources cache. Nothing is read when the item has no
    id to compare with, nor for a result that already lists ids. With `whole`, the
    best few are read whatever the item holds, and their record's ids join those the
    result lists, so results at two sources can be compared with each other. A record
    that cannot be read is kept as it was: the person can still judge it.
    """
    if not known and not whole:
        return list(candidates)
    best = candidates[:MAX_READ]
    read = await side_by_side(
        _identifiers(provider, kind, candidate, whole=whole) for candidate in best
    )
    return [
        replace(candidate, identifiers=ids) if ids else candidate
        for candidate, ids in zip(best, read, strict=True)
    ] + list(candidates[MAX_READ:])


async def _identifiers(
    provider: EnrichmentProvider, kind: str, candidate: Candidate, *, whole: bool
) -> tuple[str, ...]:
    """What the candidate lists, or else (with `whole`, too) what its record states."""
    if candidate.identifiers and not whole:
        return candidate.identifiers
    try:
        record = await provider.fetch(kind, candidate.external_id)
    except ProviderBusyError, ProviderUnavailableError, NotFoundError:
        return candidate.identifiers
    return tuple(dict.fromkeys((*candidate.identifiers, *record.identifiers)))
