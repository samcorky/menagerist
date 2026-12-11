"""Turning a value into one a field of a given kind can hold."""

import pytest

from app.shared_kernel.value_conversion import (
    MAX_ORDERED_ITEMS,
    MAX_TAG_LENGTH,
    MAX_TAGS,
    ConverterRegistry,
    default_converters,
    value_converters,
)

TEXTUAL = ["text", "longtext"]


@pytest.mark.parametrize("kind", TEXTUAL)
def test_text_takes_a_string_as_it_is(kind: str) -> None:
    """A title stays a title."""
    assert value_converters.convert("Dune", kind) == "Dune"


@pytest.mark.parametrize("kind", TEXTUAL)
def test_text_takes_a_number_as_its_digits(kind: str) -> None:
    """A page count can fill a text field."""
    assert value_converters.convert(412, kind) == "412"
    assert value_converters.convert(4.5, kind) == "4.5"
    assert value_converters.convert(412.0, kind) == "412"


@pytest.mark.parametrize("kind", TEXTUAL)
def test_text_joins_a_list_with_commas(kind: str) -> None:
    """Several authors become one line."""
    assert value_converters.convert(["Frank Herbert", "Brian Herbert"], kind) == (
        "Frank Herbert, Brian Herbert"
    )
    mixed = ["Frank Herbert", " ", 7]
    assert value_converters.convert(mixed, kind) == "Frank Herbert, 7"


@pytest.mark.parametrize("kind", TEXTUAL)
@pytest.mark.parametrize(
    "value", [None, "", "   ", [], [" "], {"a": 1}, [{"a": 1}], True, object()]
)
def test_text_refuses_what_has_no_text(kind: str, value: object) -> None:
    """Nothing, a dictionary or a nested list has no sensible text."""
    assert value_converters.convert(value, kind) is None


def test_a_number_takes_a_number_or_text_that_is_one() -> None:
    """Whole numbers stay whole."""
    assert value_converters.convert(412, "number") == 412
    assert value_converters.convert(4.5, "number") == 4.5
    assert value_converters.convert(412.0, "number") == 412
    assert value_converters.convert(" 412 ", "number") == 412
    assert value_converters.convert("4.5", "number") == 4.5


@pytest.mark.parametrize("value", [None, True, "four", "", [412], float("nan")])
def test_a_number_refuses_what_is_not_a_number(value: object) -> None:
    """A bool is not a count, and text that is not numeric is not a number."""
    assert value_converters.convert(value, "number") is None


def test_a_partial_date_takes_a_year() -> None:
    """A publish year fills a year-precision date."""
    assert value_converters.convert(1990, "partialdate") == "1990"
    assert value_converters.convert("1990", "partialdate") == "1990"


@pytest.mark.parametrize(
    ("value", "stored"),
    [
        ("1964-09-02", "1964-09-02"),
        ("1964-09", "1964-09"),
        ("March 1990", "1990-03"),
        ("9 Sept 1964", "1964-09-09"),
    ],
)
def test_a_partial_date_takes_as_much_of_a_date_as_is_written(
    value: str, stored: str
) -> None:
    """A birthday, a month or a year, written any way, is stored as written."""
    assert value_converters.convert(value, "partialdate") == stored


@pytest.mark.parametrize("value", [None, 90, 19900, "90", "1990-13", True, ["1990"]])
def test_a_partial_date_refuses_what_is_not_a_date(value: object) -> None:
    """No year, an impossible month or something that is not text is refused."""
    assert value_converters.convert(value, "partialdate") is None


@pytest.mark.parametrize(
    ("value", "stored"),
    [("1964-09-02", "1964-09-02"), ("9 Sept 1964", "1964-09-09")],
)
def test_a_date_takes_a_whole_date(value: str, stored: str) -> None:
    """A birthday from a source fills a date field."""
    assert value_converters.convert(value, "date") == stored


@pytest.mark.parametrize("value", ["1964", "March 1990", "1964-02-30", 1964, None])
def test_a_date_refuses_a_date_with_no_day(value: object) -> None:
    """A day is never made up to fill a date field."""
    assert value_converters.convert(value, "date") is None


def test_a_web_address_takes_an_http_or_https_string() -> None:
    """A source's page link fills a link field."""
    assert value_converters.convert("https://openlibrary.org/books/OL1M", "url") == (
        "https://openlibrary.org/books/OL1M"
    )
    assert value_converters.convert("http://example.com/a?b=1", "url") == (
        "http://example.com/a?b=1"
    )


@pytest.mark.parametrize(
    "value", [None, "", "openlibrary.org", "javascript:alert(1)", "https://a b", 7]
)
def test_a_web_address_refuses_anything_else(value: object) -> None:
    """Other schemes, spaces and non-strings are not web addresses."""
    assert value_converters.convert(value, "url") is None


def test_tags_take_a_list_of_strings() -> None:
    """Subjects become tags, tidied."""
    assert value_converters.convert([" Science fiction ", "Dune", ""], "tags") == [
        "Science fiction",
        "Dune",
    ]


def test_tags_are_capped_in_number_and_length_and_never_fail() -> None:
    """A source with thousands of subjects gives a bounded list."""
    many = [f"subject {n}" for n in range(5000)]
    long = ["x" * 500]

    tags = value_converters.convert(many, "tags")
    assert isinstance(tags, list)
    assert len(tags) == MAX_TAGS
    assert value_converters.convert(long, "tags") == ["x" * MAX_TAG_LENGTH]


@pytest.mark.parametrize("value", [None, "Dune", 7, {"a": 1}, [], [1, 2], [" "]])
def test_tags_refuse_what_is_not_a_list_of_strings(value: object) -> None:
    """A single string is not a list of tags."""
    assert value_converters.convert(value, "tags") is None


def test_an_ordered_list_takes_a_list_of_strings_up_to_a_cap() -> None:
    """Order is kept, blanks dropped, and a long list is cut."""
    assert value_converters.convert(["b", " ", "a"], "list") == ["b", "a"]
    many = [str(n) for n in range(MAX_ORDERED_ITEMS + 50)]
    converted = value_converters.convert(many, "list")
    assert isinstance(converted, list)
    assert len(converted) == MAX_ORDERED_ITEMS


@pytest.mark.parametrize("value", [None, "a", 7, [], [1], {"a": 1}])
def test_an_ordered_list_refuses_what_is_not_a_list_of_strings(value: object) -> None:
    """Only a list of strings is converted."""
    assert value_converters.convert(value, "list") is None


def test_every_built_in_kind_has_a_converter() -> None:
    """The kinds the application converts to are registered by default."""
    assert default_converters().kinds() == frozenset(
        {
            "text",
            "longtext",
            "number",
            "date",
            "partialdate",
            "url",
            "tags",
            "list",
            "location",
        }
    )


def test_a_place_with_a_point_fills_a_location() -> None:
    """It is marked as looked up, with the name where it has one."""
    named = {"lat": 50.2, "lon": -5, "label": " Truro "}

    assert value_converters.convert(named, "location") == {
        "lat": 50.2,
        "lon": -5,
        "label": "Truro",
        "source": "lookup",
    }
    assert value_converters.convert({"lat": 0, "lon": 0}, "location") == {
        "lat": 0,
        "lon": 0,
        "source": "lookup",
    }


@pytest.mark.parametrize(
    "value",
    ["Truro", None, {"lat": 1}, {"lat": 91, "lon": 0}, {"lat": True, "lon": 0}],
)
def test_words_and_half_points_are_not_a_location(value: object) -> None:
    """Nothing here turns a name into a point."""
    assert value_converters.convert(value, "location") is None


def test_a_place_fills_a_text_field_with_its_name() -> None:
    """A field kept as words goes on working."""
    place = {"lat": 50.2, "lon": -5, "label": "Truro"}

    assert value_converters.convert(place, "text") == "Truro"
    assert value_converters.convert({"lat": 1, "lon": 1}, "text") is None


def test_a_kind_with_no_converter_converts_nothing() -> None:
    """An unknown kind is not an error: the value just has nowhere to go."""
    assert value_converters.convert("Dune", "money") is None


def test_a_new_kind_can_be_registered_and_used() -> None:
    """Later kinds, such as money, plug in without changing the callers."""
    registry = ConverterRegistry()
    registry.register("shout", lambda value: str(value).upper())

    assert registry.convert("dune", "shout") == "DUNE"
    assert registry.kinds() == frozenset({"shout"})


def test_two_converters_for_one_kind_is_a_mistake() -> None:
    """A repeated kind is a wiring error, caught when it is registered."""
    registry = default_converters()

    with pytest.raises(ValueError, match="already a converter"):
        registry.register("text", str)
