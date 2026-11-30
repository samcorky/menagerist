import pytest

from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind

FILMS = ProviderInfo(
    key="films",
    label="Film database",
    needs_api_key=True,
    kinds=(
        RecordKind(key="movie", label="Movies"),
        RecordKind(key="person", label="People"),
    ),
)
BOOKS = ProviderInfo(
    key="books", label="Book database", kinds=(RecordKind(key="book", label="Books"),)
)


@pytest.fixture
def films() -> InMemoryEnrichmentProvider:
    """A film provider with two movies and one person."""
    return InMemoryEnrichmentProvider(
        FILMS,
        {
            "movie": {
                "m1": ("The Matrix", {"year": 1999}),
                "m2": ("The Matrix Reloaded", {"year": 2003}),
            },
            "person": {"p1": ("Keanu Reeves", {"born": 1964})},
        },
    )


@pytest.fixture
def books() -> InMemoryEnrichmentProvider:
    """A book provider with one book."""
    return InMemoryEnrichmentProvider(BOOKS, {"book": {"b1": ("Dune", {"pages": 412})}})
