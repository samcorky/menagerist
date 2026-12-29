"""Identifiers that more than one source gives a record, so one thing is known at each.

A match keeps the identifiers its record has, as `scheme:value` text in one form per
scheme, so the same film at TMDB and the book it is based on at Open Library meet on a
shared Wikidata or IMDb id, and two editions of a book on their ISBN-13. Plain functions
with no I/O.

A source's own record numbers (`tmdbmovie`, `olauthor`) are schemes too: a source
such as Wikidata states them, which is how two sources that share no other id meet.

One scheme is kept apart: `olwork`, the Open Library work an edition belongs to. Two
editions of a work are not the same thing (each is its own copy, and can be its own
item), so a work never makes a record yours; it only finds the other editions you have.
"""

import re
from typing import TYPE_CHECKING, Final

from app.modules.enrichment.domain.book_identifiers import normalise_isbn

if TYPE_CHECKING:
    from collections.abc import Iterable

_IMDB: Final = re.compile(r"(?:tt|nm)[0-9]{7,10}")
_WIKIDATA: Final = re.compile(r"Q[1-9][0-9]{0,11}")
_OPEN_LIBRARY_WORK: Final = re.compile(r"(?:/works/)?(OL[0-9]{1,12}W)")
_OPEN_LIBRARY_AUTHOR: Final = re.compile(r"(?:/authors/)?(OL[0-9]{1,12}A)")
_NUMBER: Final = re.compile(r"[1-9][0-9]{0,11}")
# Schemes whose value may be written as a path, of which the first group is kept.
_PATHED: Final = {"olwork": _OPEN_LIBRARY_WORK, "olauthor": _OPEN_LIBRARY_AUTHOR}
# MusicBrainz names an artist, a release group and a release by a UUID, each its own
# scheme.
_UUID: Final = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
)
_MUSICBRAINZ: Final = frozenset({"mbartist", "mbgroup", "mbrelease"})
# Authority files and Discogs name a thing by a number; an ISNI is sixteen digits (the
# last may be an X), written with or without spaces.
_DIGITS: Final = re.compile(r"[1-9][0-9]{0,11}")
# VIAF's newer numbers are far longer, up to 22 digits.
_VIAF: Final = re.compile(r"[1-9][0-9]{0,21}")
_ISNI: Final = re.compile(r"[0-9]{15}[0-9X]")
# A manufacturer's part number. Makers share some (several make an LM317T), so it only
# finds a part at a source; no source gives it as an id of its records.
_MPN: Final = re.compile(r"[A-Z0-9][A-Z0-9 ./#+,()-]{0,79}")
# Epic's ids for a game are letters and digits.
_EPIC: Final = re.compile(r"[0-9a-z_-]{1,64}")
_DISCOGS: Final = frozenset(
    {"discogsartist", "discogsrelease", "discogsmaster", "discogslabel"}
)
# A product barcode (UPC, EAN) is 8 to 14 digits, however many leading zeros it was
# written with, so it is kept as 14 digits.
_BARCODE: Final = re.compile(r"[0-9]{8,14}")
# TMDB and TVmaze number each kind of record separately, so each is a scheme.
# TheTVDB's number for a series is one TVmaze states.
_NUMBERED: Final = frozenset(
    {
        "tmdbmovie",
        "tmdbtv",
        "tmdbperson",
        "tvmazetv",
        "tvmazeperson",
        "tvmazeepisode",
        "tvdbtv",
        "steam",
        "gog",
        "giantbomb",
    }
)
# Kinds that sources name differently but that are the same sort of thing.
_SAME_KINDS: Final = (
    ("person", "author", "artist"),
    ("release_group", "master"),
)
# Schemes naming what a record is an edition of, rather than the record itself.
_WORK_SCHEMES: Final = ("olwork:",)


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
    if pattern := _PATHED.get(scheme):
        found = pattern.fullmatch(text)
        return f"{scheme}:{found.group(1)}" if found else None
    if scheme in _NUMBERED:
        return f"{scheme}:{text}" if _NUMBER.fullmatch(text) else None
    if scheme == "isbn":
        isbn = normalise_isbn(text)
        return f"isbn:{_isbn_13(isbn)}" if isbn else None
    if scheme == "epicgames":
        lower = text.lower()
        return f"epicgames:{lower}" if _EPIC.fullmatch(lower) else None
    return _music_identifier(scheme, text)


def _music_identifier(scheme: str, text: str) -> str | None:
    """The ids of a music source, the files it links, and a product's numbers."""
    if scheme in _MUSICBRAINZ:
        lower = text.lower()
        return f"{scheme}:{lower}" if _UUID.fullmatch(lower) else None
    if scheme in _DISCOGS or scheme == "viaf":
        number = _VIAF if scheme == "viaf" else _DIGITS
        return f"{scheme}:{text}" if number.fullmatch(text) else None
    if scheme == "isni":
        compact = re.sub(r"[ -]", "", text).upper()
        return f"isni:{compact}" if _ISNI.fullmatch(compact) else None
    if scheme == "barcode":
        digits = re.sub(r"[ -]", "", text)
        return f"barcode:{digits.zfill(14)}" if _BARCODE.fullmatch(digits) else None
    if scheme == "mpn":
        compact = " ".join(text.split()).upper()
        return f"mpn:{compact}" if _MPN.fullmatch(compact) else None
    return None


def identifiers(pairs: Iterable[tuple[str, object]]) -> tuple[str, ...]:
    """Each usable identifier once, in order, from `(scheme, value)` pairs."""
    found = {identifier(scheme, raw) for scheme, raw in pairs}
    return tuple(sorted(found - {None}))  # type: ignore[arg-type]


def works(found: Iterable[str]) -> tuple[str, ...]:
    """The identifiers that name what a record is an edition of."""
    return tuple(i for i in found if i.startswith(_WORK_SCHEMES))


def same_thing(found: Iterable[str]) -> tuple[str, ...]:
    """The identifiers that name the record itself, so a match on one is the same."""
    return tuple(i for i in found if not i.startswith(_WORK_SCHEMES))


def same_kinds(kind: str) -> tuple[str, ...]:
    """`kind` and what other sources call the same sort of thing, `kind` first."""
    for names in _SAME_KINDS:
        if kind in names:
            return (kind, *(name for name in names if name != kind))
    return (kind,)
