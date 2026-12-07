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


def test_a_provider_does_not_allow_saving_its_pictures_unless_it_says_so() -> None:
    """Saving a source's pictures is opt-in, so a new source has to say yes."""
    from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind

    kinds = (RecordKind(key="movie", label="Movies"),)

    assert ProviderInfo(key="a", label="A", kinds=kinds).pictures_saveable is False
    assert (
        ProviderInfo(
            key="a", label="A", kinds=kinds, pictures_saveable=True
        ).pictures_saveable
        is True
    )
