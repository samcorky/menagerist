"""Reading a date, or as much of one as is written, out of text."""

import pytest

from app.shared_kernel.dates import DateParts, first_two_numbers, read_date


@pytest.mark.parametrize(
    ("text", "iso"),
    [
        ("1964", "1964"),
        ("1964-09", "1964-09"),
        ("1964-09-02", "1964-09-02"),
        ("09/1964", "1964-09"),
        ("Oct-18", "2018-10"),
        ("Sept. 1964", "1964-09"),
        ("December 2026", "2026-12"),
        ("9 Sept 1964", "1964-09-09"),
        ("3rd of May, 1999", "1999-05-03"),
        ("May 3 1999", "1999-05-03"),
        ("Born 3 December 1965 in London", "1965-12-03"),
        ("c. 1964", "1964"),
        ("  1964-09-02  ", "1964-09-02"),
    ],
)
def test_a_date_is_read_to_the_parts_written(text: str, iso: str) -> None:
    """ISO, numbers, month names and a date inside a line all read the same way."""
    parts = read_date(text)

    assert parts is not None
    assert parts.iso() == iso


def test_a_part_that_is_not_written_is_never_made_up() -> None:
    """December 2026 is a month, not the first of it."""
    assert read_date("December 2026") == DateParts(year=2026, month=12, day=None)
    assert read_date("2026") == DateParts(year=2026, month=None, day=None)


def test_three_numbers_follow_the_order_given() -> None:
    """03/12/2026 is the 3rd of December day first and the 12th of March month first."""
    assert read_date("03/12/2026") == DateParts(year=2026, month=12, day=3)
    assert read_date("03/12/2026", day_first=False) == DateParts(
        year=2026, month=3, day=12
    )


def test_a_two_digit_year_after_a_month_pivots_at_fifty() -> None:
    """Oct-49 is 2049 and Oct-50 is 1950."""
    assert read_date("Oct-49") == DateParts(year=2049, month=10, day=None)
    assert read_date("Oct-50") == DateParts(year=1950, month=10, day=None)
    assert read_date("19/08/19") == DateParts(year=2019, month=8, day=19)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "hello",
        "90",
        "19900",
        "1990-13",
        "1964-02-30",
        "32 May 1999",
        "13/2024",
        "31/02/2024",
        "Episode 12",
        "10:30",
        "Season 3 (2019)",
        "1 2",
        "the 1990s",
    ],
)
def test_text_with_no_whole_date_is_refused(text: str) -> None:
    """No year, an impossible date or a lone number is refused, not guessed."""
    assert read_date(text) is None


def test_the_first_two_numbers_of_a_numeric_date() -> None:
    """What the day and month order is suggested from."""
    assert first_two_numbers("19/08/2019") == (19, 8)
    assert first_two_numbers("2019-08-19") is None
