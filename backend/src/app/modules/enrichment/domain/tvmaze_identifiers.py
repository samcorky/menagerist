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


@dataclass(frozen=True, kw_only=True)
class TvmazeReference:
    """A record a person named by number; `kind` is None where the text says none."""

    id: str
    kind: str | None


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
