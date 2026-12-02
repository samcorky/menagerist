"""Identifiers that more than one source gives a record, so one thing is known at each.

A match keeps the identifiers its record has, as `scheme:value` text in one form per
scheme, so the same film at TMDB and the book it is based on at Open Library meet on a
shared Wikidata or IMDb id, and two editions of a book on their ISBN-13. Plain functions
with no I/O.
"""

import re
from typing import TYPE_CHECKING, Final

from app.modules.enrichment.domain.book_identifiers import normalise_isbn

if TYPE_CHECKING:
    from collections.abc import Iterable

_IMDB: Final = re.compile(r"(?:tt|nm)[0-9]{7,10}")
_WIKIDATA: Final = re.compile(r"Q[1-9][0-9]{0,11}")


def _isbn_13(isbn: str) -> str:
    """An ISBN-10 as the ISBN-13 that names the same book; an ISBN-13 as it is."""
    if len(isbn) == 13:
        return isbn
    body = "978" + isbn[:9]
    total = sum(int(char) * (3 if index % 2 else 1) for index, char in enumerate(body))
    return body + str((10 - total % 10) % 10)


def identifier(scheme: str, raw: object) -> str | None:
    """`scheme:value` in its one form; None for a scheme not shared or a bad value."""
    if not isinstance(raw, str) or not raw:
        return None
    text = raw.strip()
    if scheme == "imdb":
        return f"imdb:{text}" if _IMDB.fullmatch(text) else None
    if scheme == "wikidata":
        upper = text.upper()
        return f"wikidata:{upper}" if _WIKIDATA.fullmatch(upper) else None
    if scheme == "isbn":
        isbn = normalise_isbn(text)
        return f"isbn:{_isbn_13(isbn)}" if isbn else None
    return None


def identifiers(pairs: Iterable[tuple[str, object]]) -> tuple[str, ...]:
    """Each usable identifier once, in order, from `(scheme, value)` pairs."""
    found = {identifier(scheme, raw) for scheme, raw in pairs}
    return tuple(sorted(found - {None}))  # type: ignore[arg-type]
