"""Identifiers two sources share, so one thing is recognised at both."""

import pytest

from app.modules.enrichment.domain.record_identifiers import (
    identifier,
    identifiers,
    same_kinds,
    same_thing,
    works,
)


@pytest.mark.parametrize(
    ("scheme", "raw", "expected"),
    [
        ("imdb", "tt1160419", "imdb:tt1160419"),
        ("imdb", " nm0000123 ", "imdb:nm0000123"),
        ("imdb", "1160419", None),
        ("imdb", "", None),
        ("wikidata", "q42", "wikidata:Q42"),
        ("wikidata", "Q", None),
        ("wikidata", "42", None),
        ("isbn", "978-0-441-17271-9", "isbn:9780441172719"),
        ("isbn", "0-441-17271-7", "isbn:9780441172719"),
        ("isbn", "0441172718", None),
        ("isbn", None, None),
        ("imdb", 1160419, None),
        ("doi", "10.1000/182", None),
        ("olwork", "OL45804W", "olwork:OL45804W"),
        ("olwork", "/works/OL45804W", "olwork:OL45804W"),
        ("olwork", "OL7353617M", None),
        ("steam", "620", "steam:620"),
        ("gog", "1207664663", "gog:1207664663"),
        ("giantbomb", "3030-21662", None),
        ("epicgames", "Fortnite", "epicgames:fortnite"),
        ("epicgames", "no spaces", None),
    ],
)
def test_an_identifier_is_kept_in_one_form_or_not_at_all(
    scheme: str, raw: object, expected: str | None
) -> None:
    """An ISBN-10 becomes its ISBN-13, so two editions meet; junk is dropped."""
    assert identifier(scheme, raw) == expected


def test_a_records_identifiers_are_each_kept_once_in_order() -> None:
    """The same thing given twice, or in another form, is one identifier."""
    assert identifiers(
        [
            ("isbn", "0441172717"),
            ("imdb", "tt1160419"),
            ("isbn", "9780441172719"),
            ("wikidata", "nonsense"),
        ]
    ) == ("imdb:tt1160419", "isbn:9780441172719")


def test_a_work_is_kept_apart_from_what_names_the_same_thing() -> None:
    """Two editions of one work are two things: the work only finds the other."""
    found = ("imdb:tt1160419", "isbn:9780441172719", "olwork:OL45804W")

    assert same_thing(found) == ("imdb:tt1160419", "isbn:9780441172719")
    assert works(found) == ("olwork:OL45804W",)


@pytest.mark.parametrize(
    ("scheme", "raw", "expected"),
    [
        ("tmdbmovie", "603", "tmdbmovie:603"),
        ("tmdbtv", "1396", "tmdbtv:1396"),
        ("tmdbperson", " 5576 ", "tmdbperson:5576"),
        ("tmdbmovie", "0603", None),
        ("tmdbmovie", "tt0133093", None),
        ("olauthor", "/authors/OL79034A", "olauthor:OL79034A"),
        ("olauthor", "OL45804W", None),
        (
            "mbartist",
            "B10BBBFC-CF9E-42E0-BE17-E2C3E1D2600D",
            "mbartist:b10bbbfc-cf9e-42e0-be17-e2c3e1d2600d",
        ),
        (
            "mbrelease",
            "cf754b8b-fc50-47b5-b460-a94c61b2fef3",
            "mbrelease:cf754b8b-fc50-47b5-b460-a94c61b2fef3",
        ),
        (
            "mbgroup",
            "9162580e-5df4-32de-80cc-f45a8d8a9b1d",
            "mbgroup:9162580e-5df4-32de-80cc-f45a8d8a9b1d",
        ),
        ("mbartist", "not-a-uuid", None),
        ("discogsartist", "82730", "discogsartist:82730"),
        ("discogsmaster", "0", None),
        ("discogsrelease", "abc", None),
        ("viaf", "109557338", "viaf:109557338"),
        ("viaf", "366161938144039870007", "viaf:366161938144039870007"),
        ("viaf", "viaf.org/109557338", None),
        ("isni", "0000 0001 2170 7484", "isni:0000000121707484"),
        ("isni", "000000012170748x", "isni:000000012170748X"),
        ("isni", "1234", None),
    ],
)
def test_one_sources_own_numbers_are_ids_others_can_pass_on(
    scheme: str, raw: str, expected: str | None
) -> None:
    """A bridge such as Wikidata states them, so they match and look records up."""
    assert identifier(scheme, raw) == expected


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("person", ("person", "author", "artist")),
        ("author", ("author", "person", "artist")),
        ("artist", ("artist", "person", "author")),
        ("movie", ("movie",)),
    ],
)
def test_sources_that_name_a_kind_differently_still_meet(
    kind: str, expected: tuple[str, ...]
) -> None:
    """An author at one source is a person, or an artist, at another."""
    assert same_kinds(kind) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("602567713449", "barcode:00602567713449"),
        ("00602567713449", "barcode:00602567713449"),
        ("0 602567 713449", "barcode:00602567713449"),
        ("12345", None),
        ("abc", None),
    ],
)
def test_a_barcode_is_the_same_however_many_zeros_it_was_written_with(
    raw: str, expected: str | None
) -> None:
    """A UPC and its EAN-13 form name one product, so they match."""
    assert identifier("barcode", raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("lm317t", "mpn:LM317T"),
        ("  LM317T/LF01 ", "mpn:LM317T/LF01"),
        ("RC0603  FR-07", "mpn:RC0603 FR-07"),
        ("-LM317", None),
        ("LM317<script>", None),
    ],
)
def test_a_part_number_is_read_in_capitals_with_its_spaces_closed_up(
    raw: str, expected: str | None
) -> None:
    """A maker's part number in one form, whichever case it was typed in."""
    assert identifier("mpn", raw) == expected
