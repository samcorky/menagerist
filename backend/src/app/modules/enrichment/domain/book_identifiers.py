"""Reading what people type for a book: an ISBN with hyphens, a free-text publish date.

Plain functions with no I/O, shared by every book source.
"""

import re
import unicodedata
from typing import Final

# A hyphen, a non-breaking hyphen, a dash or a minus, as copied from web pages.
_SEPARATORS: Final = re.compile(r"[\s\-\u2010-\u2015\u2212]")
# "ISBN", "ISBN-13", "isbn: " as printed on a book.
_LABEL: Final = re.compile(r"\s*isbn(?:-?1[03])?\s*:?", re.IGNORECASE)
_ISBN_10: Final = re.compile(r"[0-9]{9}[0-9X]")
_ISBN_13: Final = re.compile(r"[0-9]{13}")
# Four digits on their own: not part of a longer run, but fine beside a letter.
_YEAR: Final = re.compile(r"(?<!\d)\d{4}(?!\d)")
_FIRST_YEAR: Final = 1000
_LAST_YEAR: Final = 2999


def _isbn_10_is_valid(digits: str) -> bool:
    """An ISBN-10 sums to a multiple of 11, weighting 10 down to 1, with X as ten."""
    values = [10 if char == "X" else int(char) for char in digits]
    return (
        sum(
            weight * value
            for weight, value in zip(range(10, 0, -1), values, strict=True)
        )
        % 11
        == 0
    )


def _isbn_13_is_valid(digits: str) -> bool:
    """An ISBN-13 sums to a multiple of 10, weighting 1 and 3 alternately."""
    values = [int(char) for char in digits]
    return (
        sum(value * (3 if index % 2 else 1) for index, value in enumerate(values)) % 10
        == 0
    )


def normalise_isbn(text: str) -> str | None:
    """Return `text` as a bare, valid ISBN-10 or ISBN-13, or None when it is not one.

    Full-width digits become ASCII, a leading "ISBN" label is dropped, hyphens, dashes
    and spaces are dropped, and a trailing `x` is upper-cased. The check digit is
    verified, so a number that only looks like an ISBN is not treated as one.
    """
    folded = unicodedata.normalize("NFKC", text)
    digits = _SEPARATORS.sub("", _LABEL.sub("", folded, count=1)).upper()
    if _ISBN_13.fullmatch(digits):
        return digits if _isbn_13_is_valid(digits) else None
    if _ISBN_10.fullmatch(digits):
        return digits if _isbn_10_is_valid(digits) else None
    return None


def publish_year(text: str | None) -> int | None:
    """Return the year in a free-text publish date such as "October 1, 1988", or None.

    The first run of exactly four digits between 1000 and 2999 counts, so "c1999" and
    "1066 BC" give a year and "12345" does not.
    """
    if not text:
        return None
    for found in _YEAR.findall(text):
        year = int(found)
        if _FIRST_YEAR <= year <= _LAST_YEAR:
            return year
    return None
