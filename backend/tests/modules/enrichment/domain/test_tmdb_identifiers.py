import pytest

from app.modules.enrichment.domain.tmdb_identifiers import (
    TmdbReference,
    parse_tmdb_reference,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "https://www.themoviedb.org/movie/603-the-matrix",
            TmdbReference(id="603", kind="movie", exact=True),
        ),
        (
            "  https://www.themoviedb.org/tv/1396/seasons  ",
            TmdbReference(id="1396", kind="tv", exact=True),
        ),
        (
            "https://www.themoviedb.org/en-GB/person/6384-keanu-reeves?language=en",
            TmdbReference(id="6384", kind="person", exact=True),
        ),
        (
            "themoviedb.org/movie/603",
            TmdbReference(id="603", kind="movie", exact=True),
        ),
        (
            "https://www.themoviedb.org/collection/264-back-to-the-future-collection?language=en-GB",
            TmdbReference(id="264", kind="collection", exact=True),
        ),
        ("collection/645", TmdbReference(id="645", kind="collection", exact=True)),
        ("movie/603", TmdbReference(id="603", kind="movie", exact=True)),
        ("TV/1396", TmdbReference(id="1396", kind="tv", exact=True)),
        ("tmdb:603", TmdbReference(id="603", kind=None, exact=True)),
        ("TMDB 603", TmdbReference(id="603", kind=None, exact=True)),
        ("tmdb-603", TmdbReference(id="603", kind=None, exact=True)),
        ("tmdb #603", TmdbReference(id="603", kind=None, exact=True)),
        ("603", TmdbReference(id="603", kind=None, exact=False)),
    ],
)
def test_it_reads_a_record_number_from_the_ways_people_write_one(
    text: str, expected: TmdbReference
) -> None:
    """It reads a record number from the ways people write one."""
    assert parse_tmdb_reference(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "dune",
        "tmdb",
        "tmdb:",
        "tmdb:abc",
        "0",
        "007",
        "1234567890",
        "603 the matrix",
        "https://www.themoviedb.org/",
        "https://www.themoviedb.org/movie/the-matrix",
        "https://www.themoviedb.org/network/213",
        "https://example.com/movie/603",
        "https://www.themoviedb.org.evil.example/movie/603",
        "9780140328721",
    ],
)
def test_it_names_no_record_for_ordinary_text(text: str) -> None:
    """It names no record for ordinary text."""
    assert parse_tmdb_reference(text) is None
