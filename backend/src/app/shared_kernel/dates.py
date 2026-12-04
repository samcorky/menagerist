"""Reading a date, or as much of one as is written, out of text.

Every place that takes a date as text (an import's cell, a source's value) reads it
here, so "December 2026", "9 Sept 1964" and "1964-09-02" mean the same everywhere. A
part the text does not give is never made up: "December 2026" is a year and a month,
not the first of December, so it fits a partial date field but not a date field.

The layouts an import documents (ISO, `08/2019`, `Oct-18`, `19/08/2019`) are read by
pattern first, with the day and month order the caller gives. Anything else goes to
dateutil, which knows month names and finds a date inside a longer line; it is asked
twice with different defaults, so a part it filled in from a default shows up as one
that differs between the two answers.
"""

import re
from datetime import date, datetime
from typing import Final, NamedTuple

from dateutil import parser

_ISO: Final = re.compile(r"(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?")
_MONTH_YEAR: Final = re.compile(r"(\d{1,2})/(\d{4})")
_MONTH_NAME_YEAR: Final = re.compile(r"([A-Za-z]+)\.?[ -](\d{2}|\d{4})")
_THREE_NUMBERS: Final = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})")
_FOUR_DIGITS: Final = re.compile(r"(?<!\d)\d{4}(?!\d)")
_MONTH_NAMES: Final = (
    "january february march april may june july august september october november "
    + "december"
).split()
_MONTHS: Final = {
    **{name: number for number, name in enumerate(_MONTH_NAMES, start=1)},
    **{name[:3]: number for number, name in enumerate(_MONTH_NAMES, start=1)},
    "sept": 9,
}
_FULL_YEAR_DIGITS: Final = 4
_PIVOT: Final = 50
# Two defaults that differ in every part, and both have a 31st, a 29th of February
# aside, so a written day is never refused because of the default month.
_DEFAULTS: Final = (datetime(2000, 1, 1), datetime(2004, 12, 28))


class DateParts(NamedTuple):
    """The parts of a date as written; a month or day left out is None."""

    year: int
    month: int | None
    day: int | None

    def iso(self) -> str:
        """Return the parts written as `YYYY`, `YYYY-MM` or `YYYY-MM-DD`."""
        if self.month is None:
            return f"{self.year:04d}"
        if self.day is None:
            return f"{self.year:04d}-{self.month:02d}"
        return f"{self.year:04d}-{self.month:02d}-{self.day:02d}"


def read_date(text: str, *, day_first: bool = True) -> DateParts | None:
    """Return the date `text` gives, as far as it is written, or None if it gives none.

    `day_first` says how to read three numbers such as `03/12/2026`.
    """
    text = text.strip()
    found = _by_pattern(text, day_first=day_first)
    if found is None:
        found = _by_parser(text, day_first=day_first)
    return found if found is not None and _is_real(found) else None


def first_two_numbers(text: str) -> tuple[int, int] | None:
    """Return the first two numbers of a date written as three, such as `19/08/2019`."""
    found = _THREE_NUMBERS.fullmatch(text.strip())
    return None if found is None else (int(found[1]), int(found[2]))


def _by_pattern(text: str, *, day_first: bool) -> DateParts | None:
    if found := _ISO.fullmatch(text):
        year, month, day = found.groups()
        return DateParts(int(year), _optional(month), _optional(day))
    if found := _MONTH_YEAR.fullmatch(text):
        return DateParts(int(found[2]), int(found[1]), None)
    if (found := _MONTH_NAME_YEAR.fullmatch(text)) and (
        month := _MONTHS.get(found[1].casefold())
    ):
        return DateParts(_year(found[2]), month, None)
    if found := _THREE_NUMBERS.fullmatch(text):
        first, second = int(found[1]), int(found[2])
        day, month = (first, second) if day_first else (second, first)
        return DateParts(_year(found[3]), month, day)
    return None


def _by_parser(text: str, *, day_first: bool) -> DateParts | None:
    try:
        one, two = (
            parser.parse(text, default=default, fuzzy=True, dayfirst=day_first)
            for default in _DEFAULTS
        )
    except ValueError, OverflowError:
        return None
    # A year has to be written in full: dateutil reads "90" as 1990.
    if one.year != two.year or str(one.year) not in _FOUR_DIGITS.findall(text):
        return None
    # dateutil reads a lone number beside a year as its month, so a day is never
    # written without one.
    month = one.month if one.month == two.month else None
    day = one.day if one.day == two.day else None
    return DateParts(one.year, month, day)


def _is_real(parts: DateParts) -> bool:
    if parts.month is None:
        return True
    if not 1 <= parts.month <= 12:
        return False
    try:
        date(parts.year, parts.month, parts.day or 1)
    except ValueError:
        return False
    return True


def _optional(digits: str | None) -> int | None:
    return None if digits is None else int(digits)


def _year(digits: str) -> int:
    """Read a year; two digits are 2000 to 2049 for 00 to 49 and 1950 to 1999 after."""
    year = int(digits)
    if len(digits) == _FULL_YEAR_DIGITS:
        return year
    return 2000 + year if year < _PIVOT else 1900 + year
