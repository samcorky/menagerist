"""Which season or episode of a series the words name.

Plain functions with no I/O. A source searches no season or episode by name, so one is
named by its series and numbers: `Doctor Who S2E3`, `Doctor Who 2x03`,
`Doctor Who series 2`.
"""

import re
from dataclasses import dataclass
from typing import Final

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
class SeriesPart:
    """A season, or one episode of it, of the series `name` says."""

    name: str
    season: int
    episode: int | None


def parse_series_part(text: str) -> SeriesPart | None:
    """Return the season or episode `text` numbers, or None when it numbers none."""
    found = _PART.fullmatch(text.strip())
    if found is None:
        return None
    season = found.group("s1") or found.group("s2") or found.group("s3")
    episode = found.group("e1") or found.group("e2") or found.group("e3")
    return SeriesPart(
        name=found.group("name"),
        season=int(season),
        episode=int(episode) if episode else None,
    )
