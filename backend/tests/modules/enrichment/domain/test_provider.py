from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.modules.enrichment.adapters.providers.in_memory_provider import (
        InMemoryEnrichmentProvider,
    )


def test_a_provider_says_which_kinds_it_searches(
    films: InMemoryEnrichmentProvider,
) -> None:
    """A kind is found by its key, and a kind it does not search is None."""
    movie = films.info.kind("movie")

    assert movie is not None
    assert movie.label == "Movies"
    assert films.info.kind("song") is None
