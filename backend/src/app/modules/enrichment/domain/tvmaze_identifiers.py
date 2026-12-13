"""Reading a TVmaze record's identifier from what people type or paste.

Plain functions with no I/O. A person may paste the address of a show, a person or an
episode on the TVmaze website, write `shows/210`, or `tvmaze:210`. TVmaze searches no
season or episode by name, so one is named by its series and numbers (`Doctor Who
S2E3`). A bare number is not taken for a record: a series may be named by a number.
"""

import re
from dataclasses import dataclass
from typing import Final

_ID: Final = r"[1-9][0-9]{0,8}"
_ADDRESS: Final = re.compile(
    r"(?:(?:https?://)?(?:www\.)?tvmaze\.com/)?(?P<part>shows|people|episodes)/"
    + rf"(?P<id>{_ID})(?:[/?#].*)?",
    re.IGNORECASE,
)
_SHORT: Final = re.compile(rf"tvmaze:\s*(?P<id>{_ID})", re.IGNORECASE)
_PARTS: Final = {"shows": "tv", "people": "person", "episodes": "episode"}
_SEPARATOR: Final = r"[\s:,\u2013\u2014-]+"
_PART: Final = re.compile(
    rf"(?P<name>.*?\S){_SEPARATOR}(?:"
    + r"s(?P<s1>\d{1,4})(?:\s*e(?P<e1>\d{1,4}))?"
    + r"|(?P<s2>\d{1,2})x(?P<e2>\d{1,4})"
    + r"|(?:season|series)\s*(?P<s3>\d{1,4})"
    + rf"(?:{_SEPARATOR}(?:episode|ep)\s*(?P<e3>\d{{1,4}}))?)",
    re.IGNORECASE,
)


@dataclass(frozen=True, kw_only=True)
class TvmazeReference:
    """A record a person named by number; `kind` is None where the text says none."""

    id: str
    kind: str | None


@dataclass(frozen=True, kw_only=True)
class TvmazePart:
    """A season, or one episode of it, of the series `name` says."""

    name: str
    season: int
    episode: int | None


def parse_tvmaze_part(text: str) -> TvmazePart | None:
    """Return the season or episode `text` numbers, or None when it numbers none."""
    found = _PART.fullmatch(text.strip())
    if found is None:
        return None
    season = found.group("s1") or found.group("s2") or found.group("s3")
    episode = found.group("e1") or found.group("e2") or found.group("e3")
    return TvmazePart(
        name=found.group("name"),
        season=int(season),
        episode=int(episode) if episode else None,
    )


def parse_tvmaze_reference(text: str) -> TvmazeReference | None:
    """Return the record `text` names by number, or None when it names none."""
    text = text.strip()
    found = _ADDRESS.fullmatch(text)
    if found:
        return TvmazeReference(
            id=found.group("id"), kind=_PARTS[found.group("part").lower()]
        )
    found = _SHORT.fullmatch(text)
    return TvmazeReference(id=found.group("id"), kind=None) if found else None
