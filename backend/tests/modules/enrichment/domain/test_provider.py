from typing import TYPE_CHECKING

from app.modules.enrichment.domain.provider import DataNotice, ProviderInfo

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


def test_a_source_that_asks_for_a_line_beside_its_data_links_it_to_the_record() -> None:
    """The record's own page fills the link; a source that asks nothing gives none."""
    info = ProviderInfo(
        key="discogs",
        label="Discogs",
        kinds=(),
        data_notice="Data provided by Discogs.",
        record_page="https://www.discogs.com/{kind}/{id}",
    )

    assert info.notice_for("release", "249504") == DataNotice(
        text="Data provided by Discogs.",
        url="https://www.discogs.com/release/249504",
    )
    assert ProviderInfo(key="x", label="X", kinds=()).notice_for("a", "1") is None
