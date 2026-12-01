"""Reading a TMDB record's identifier from what people type or paste.

Plain functions with no I/O. A person may paste a record's address from the TMDB
website, write `tmdb:603`, or type the number on its own. A bare number may equally be
a title (a film called "1984"), so it is marked as not exact and the caller searches
for it as well.
"""

import re
from dataclasses import dataclass
from typing import Final

_ID: Final = r"[1-9][0-9]{0,8}"
_KINDS: Final = "movie|tv|person|collection"
# `https://www.themoviedb.org/movie/603-the-matrix` and its sub-pages, with or without
# a language prefix (`/en-GB/`) or a scheme; the slug after the number is decoration.
_HOST: Final = r"(?:https?://)?(?:www\.)?themoviedb\.org/"
_LANGUAGE: Final = r"(?:[a-z]{2}(?:-[A-Z]{2})?/)?"
_ADDRESS: Final = re.compile(
    _HOST + _LANGUAGE + rf"(?P<kind>{_KINDS})/(?P<id>{_ID})(?:[-/?#].*)?",
    re.IGNORECASE,
)
_PATH: Final = re.compile(rf"(?P<kind>{_KINDS})/(?P<id>{_ID})", re.IGNORECASE)
_LABELLED: Final = re.compile(rf"tmdb\s*[:#\-]?\s*(?P<id>{_ID})", re.IGNORECASE)
_BARE: Final = re.compile(_ID)


@dataclass(frozen=True, kw_only=True)
class TmdbReference:
    """A record a person named by its number, and whether the text can only mean it.

    `kind` is set when the text said which kind of record it is (an address, or
    `movie/603`): TMDB numbers films, series and people separately, so another kind's
    number is not this record. `exact` is false for a bare number, which may be a title.
    """

    id: str
    kind: str | None
    exact: bool


def parse_tmdb_reference(text: str) -> TmdbReference | None:
    """Return the record `text` names by number, or None when it names none."""
    text = text.strip()
    for pattern in (_ADDRESS, _PATH):
        found = pattern.fullmatch(text)
        if found:
            return TmdbReference(
                id=found.group("id"), kind=found.group("kind").lower(), exact=True
            )
    found = _LABELLED.fullmatch(text)
    if found:
        return TmdbReference(id=found.group("id"), kind=None, exact=True)
    if _BARE.fullmatch(text):
        return TmdbReference(id=text, kind=None, exact=False)
    return None
