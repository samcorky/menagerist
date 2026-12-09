"""Reading the ids a name search left out."""

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from app.modules.enrichment.application.candidate_identifiers import (
    MAX_READ,
    with_identifiers,
)
from app.modules.enrichment.domain.errors import (
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.modules.enrichment.domain.provider import Candidate
from app.shared_kernel.errors import NotFoundError

if TYPE_CHECKING:
    from app.modules.enrichment.adapters.providers.in_memory_provider import (
        InMemoryEnrichmentProvider,
    )


def _candidates(films: InMemoryEnrichmentProvider) -> list[Candidate]:
    return [
        Candidate(external_id="m1", title="The Matrix"),
        Candidate(external_id="m2", title="The Matrix Reloaded"),
    ]


async def test_a_record_s_ids_are_read_when_the_search_left_them_out(
    films: InMemoryEnrichmentProvider,
) -> None:
    """The record states what the search did not."""
    films.identifiers["m1"] = ("imdb:tt1",)

    read = await with_identifiers(films, "movie", _candidates(films), {"imdb:tt1"})

    assert [c.identifiers for c in read] == [("imdb:tt1",), ()]


async def test_nothing_is_read_when_the_item_has_no_ids_to_compare(
    films: InMemoryEnrichmentProvider,
) -> None:
    """The requests would decide nothing."""
    read = await with_identifiers(films, "movie", _candidates(films), set())

    assert read == _candidates(films)
    assert films.calls == 0


async def test_ids_a_search_already_listed_are_not_read_again(
    films: InMemoryEnrichmentProvider,
) -> None:
    """The result is kept as it is."""
    listed = [replace(c, identifiers=("imdb:tt9",)) for c in _candidates(films)]

    read = await with_identifiers(films, "movie", listed, {"imdb:tt1"})

    assert read == listed
    assert films.calls == 0


async def test_only_the_best_few_are_read(films: InMemoryEnrichmentProvider) -> None:
    """The rest are returned as they were."""
    many = [Candidate(external_id=f"x{n}", title="Matrix") for n in range(MAX_READ + 2)]

    read = await with_identifiers(films, "movie", many, {"imdb:tt1"})

    assert [c.external_id for c in read] == [c.external_id for c in many]
    assert films.calls == MAX_READ


@pytest.mark.parametrize(
    "error",
    [
        ProviderBusyError("slow"),
        ProviderUnavailableError("down"),
        NotFoundError("gone"),
    ],
)
async def test_a_record_that_cannot_be_read_is_kept_as_it_was(
    films: InMemoryEnrichmentProvider, error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The person can still judge it."""

    async def fail(kind: str, external_id: str) -> object:
        raise error

    monkeypatch.setattr(films, "fetch", fail)

    read = await with_identifiers(films, "movie", _candidates(films), {"imdb:tt1"})

    assert read == _candidates(films)
