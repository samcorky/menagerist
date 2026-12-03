from typing import TYPE_CHECKING

import pytest

from app.modules.enrichment.domain.errors import UnknownRecordKindError
from app.modules.enrichment.domain.provider import Candidate, RelatedRecords
from app.shared_kernel.errors import NotFoundError

if TYPE_CHECKING:
    from app.modules.enrichment.adapters.providers.in_memory_provider import (
        InMemoryEnrichmentProvider,
    )


async def test_search_matches_titles_ignoring_case_and_limits_results(
    films: InMemoryEnrichmentProvider,
) -> None:
    """Search finds titles containing the text, best first, up to the limit."""
    provider = films

    found = await provider.search("movie", "MATRIX")
    limited = await provider.search("movie", "matrix", limit=1)

    assert [c.external_id for c in found] == ["m1", "m2"]
    assert [c.title for c in limited] == ["The Matrix"]


async def test_search_skips_the_offset_it_is_given(
    films: InMemoryEnrichmentProvider,
) -> None:
    """A later window starts after the records already shown."""
    later = await films.search("movie", "matrix", limit=1, offset=1)

    assert [c.external_id for c in later] == ["m2"]


async def test_fetch_returns_the_providers_own_fields(
    films: InMemoryEnrichmentProvider,
) -> None:
    """A fetched record carries the provider field names and values."""
    record = await films.fetch("person", "p1")

    assert (record.external_id, record.kind) == ("p1", "person")
    assert record.fields == {"born": 1964}


async def test_a_kind_the_provider_does_not_search_is_refused(
    films: InMemoryEnrichmentProvider,
) -> None:
    """Asking a film source for songs is a validation error, not an empty list."""
    with pytest.raises(UnknownRecordKindError, match="does not search 'song'"):
        await films.search("song", "x")


async def test_fetching_a_record_that_is_not_there_is_not_found(
    films: InMemoryEnrichmentProvider,
) -> None:
    """An unknown id is not found."""
    with pytest.raises(NotFoundError, match="no movie 'm9'"):
        await films.fetch("movie", "m9")


async def test_it_counts_how_often_it_was_asked(
    films: InMemoryEnrichmentProvider,
) -> None:
    """A test can see that a provider that is off was never called."""
    provider = films
    assert provider.calls == 0

    await provider.search("movie", "x")
    await provider.fetch("movie", "m1")

    assert provider.calls == 2


async def test_a_record_s_page_carries_what_the_test_links_to_it(
    films: InMemoryEnrichmentProvider,
) -> None:
    """The page is the record, its summary and its linked groups, as set up."""
    group = RelatedRecords(
        key="cast",
        label="Cast",
        kind="person",
        records=(Candidate(external_id="p1", title="Keanu Reeves"),),
    )
    films.summaries["m1"] = "A hacker learns the truth."
    films.related["m1"] = (group,)

    page = await films.record("movie", "m1")

    assert page.record.title == "The Matrix"
    assert page.summary == "A hacker learns the truth."
    assert page.related == (group,)
    with pytest.raises(NotFoundError):
        await films.record("movie", "nope")
