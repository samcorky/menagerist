"""Turning a source's value into one a field of a given kind can hold."""

import pytest

from app.modules.enrichment.domain.conversion import (
    MAX_ORDERED_ITEMS,
    MAX_TAG_LENGTH,
    MAX_TAGS,
    TargetKind,
    convert,
)

TEXTUAL = [TargetKind.TEXT, TargetKind.LONGTEXT]


@pytest.mark.parametrize("kind", TEXTUAL)
def test_text_takes_a_string_as_it_is(kind: TargetKind) -> None:
    """A title stays a title."""
    assert convert("Dune", kind) == "Dune"


@pytest.mark.parametrize("kind", TEXTUAL)
def test_text_takes_a_number_as_its_digits(kind: TargetKind) -> None:
    """A page count can fill a text field."""
    assert convert(412, kind) == "412"
    assert convert(4.5, kind) == "4.5"
    assert convert(412.0, kind) == "412"


@pytest.mark.parametrize("kind", TEXTUAL)
def test_text_joins_a_list_with_commas(kind: TargetKind) -> None:
    """Several authors become one line."""
    assert convert(["Frank Herbert", "Brian Herbert"], kind) == (
        "Frank Herbert, Brian Herbert"
    )
    assert convert(["Frank Herbert", " ", 7], kind) == "Frank Herbert, 7"


@pytest.mark.parametrize("kind", TEXTUAL)
@pytest.mark.parametrize(
    "value", [None, "", "   ", [], [" "], {"a": 1}, [{"a": 1}], True, object()]
)
def test_text_refuses_what_has_no_text(kind: TargetKind, value: object) -> None:
    """Nothing, a dictionary or a nested list has no sensible text."""
    assert convert(value, kind) is None


def test_a_number_takes_a_number_or_text_that_is_one() -> None:
    """Whole numbers stay whole."""
    assert convert(412, TargetKind.NUMBER) == 412
    assert convert(4.5, TargetKind.NUMBER) == 4.5
    assert convert(412.0, TargetKind.NUMBER) == 412
    assert convert(" 412 ", TargetKind.NUMBER) == 412
    assert convert("4.5", TargetKind.NUMBER) == 4.5


@pytest.mark.parametrize("value", [None, True, "four", "", [412], float("nan")])
def test_a_number_refuses_what_is_not_a_number(value: object) -> None:
    """A bool is not a count, and text that is not numeric is not a number."""
    assert convert(value, TargetKind.NUMBER) is None


def test_a_partial_date_takes_a_year() -> None:
    """A publish year fills a year-precision date."""
    assert convert(1990, TargetKind.PARTIAL_DATE) == "1990"
    assert convert("1990", TargetKind.PARTIAL_DATE) == "1990"


@pytest.mark.parametrize(
    "value", [None, 90, 19900, "90", "1990-13", "March 1990", True]
)
def test_a_partial_date_refuses_what_is_not_a_four_digit_year(value: object) -> None:
    """Only a plain year is converted."""
    assert convert(value, TargetKind.PARTIAL_DATE) is None


def test_a_web_address_takes_an_http_or_https_string() -> None:
    """A source's page link fills a link field."""
    assert convert("https://openlibrary.org/books/OL1M", TargetKind.URL) == (
        "https://openlibrary.org/books/OL1M"
    )
    assert convert("http://example.com/a?b=1", TargetKind.URL) == (
        "http://example.com/a?b=1"
    )


@pytest.mark.parametrize(
    "value", [None, "", "openlibrary.org", "javascript:alert(1)", "https://a b", 7]
)
def test_a_web_address_refuses_anything_else(value: object) -> None:
    """Other schemes, spaces and non-strings are not web addresses."""
    assert convert(value, TargetKind.URL) is None


def test_tags_take_a_list_of_strings() -> None:
    """Subjects become tags, tidied."""
    assert convert([" Science fiction ", "Dune", ""], TargetKind.TAGS) == [
        "Science fiction",
        "Dune",
    ]


def test_tags_are_capped_in_number_and_length_and_never_fail() -> None:
    """A source with thousands of subjects gives a bounded list."""
    many = [f"subject {n}" for n in range(5000)]
    long = ["x" * 500]

    tags = convert(many, TargetKind.TAGS)
    assert isinstance(tags, list)
    assert len(tags) == MAX_TAGS
    assert convert(long, TargetKind.TAGS) == ["x" * MAX_TAG_LENGTH]


@pytest.mark.parametrize("value", [None, "Dune", 7, {"a": 1}, [], [1, 2], [" "]])
def test_tags_refuse_what_is_not_a_list_of_strings(value: object) -> None:
    """A single string is not a list of tags."""
    assert convert(value, TargetKind.TAGS) is None


def test_an_ordered_list_takes_a_list_of_strings_up_to_a_cap() -> None:
    """Order is kept, blanks dropped, and a long list is cut."""
    assert convert(["b", " ", "a"], TargetKind.ORDERED_LIST) == ["b", "a"]
    many = [str(n) for n in range(MAX_ORDERED_ITEMS + 50)]
    converted = convert(many, TargetKind.ORDERED_LIST)
    assert isinstance(converted, list)
    assert len(converted) == MAX_ORDERED_ITEMS


@pytest.mark.parametrize("value", [None, "a", 7, [], [1], {"a": 1}])
def test_an_ordered_list_refuses_what_is_not_a_list_of_strings(value: object) -> None:
    """Only a list of strings is converted."""
    assert convert(value, TargetKind.ORDERED_LIST) is None
