"""Reading a Discogs record's identifier from what people type or paste.

Plain functions with no I/O. A person may paste a record's address from the Discogs
website, write `release/249504`, or use Discogs' own short form (`[r249504]`).
A bare number is not taken for one: it is as likely a barcode or a catalogue number.
"""

import re
from dataclasses import dataclass
from typing import Final

_ID: Final = r"[1-9][0-9]{0,11}"
_KINDS: Final = "release|master|artist|label"
# `https://www.discogs.com/release/249504-Title` with or without a language prefix
# (`/de/`) or a scheme; the words after the number are decoration.
_ADDRESS: Final = re.compile(
    r"(?:https?://)?(?:www\.)?discogs\.com/(?:[a-z]{2}(?:_[A-Z]{2})?/)?"
    + rf"(?P<kind>{_KINDS})/(?P<id>{_ID})(?:[-/?#].*)?",
    re.IGNORECASE,
)
_PATH: Final = re.compile(rf"(?P<kind>{_KINDS})/(?P<id>{_ID})", re.IGNORECASE)
_SHORT: Final = re.compile(rf"\[(?P<letter>[rmal])=?(?P<id>{_ID})\]")
_LETTERS: Final = {"r": "release", "m": "master", "a": "artist", "l": "label"}


@dataclass(frozen=True, kw_only=True)
class DiscogsReference:
    """A record a person named by its number. Each kind is numbered separately."""

    id: str
    kind: str


def parse_discogs_reference(text: str) -> DiscogsReference | None:
    """Return the record `text` names by number, or None when it names none."""
    text = text.strip()
    for pattern in (_ADDRESS, _PATH):
        found = pattern.fullmatch(text)
        if found:
            return DiscogsReference(
                id=found.group("id"), kind=found.group("kind").lower()
            )
    found = _SHORT.fullmatch(text)
    if found:
        return DiscogsReference(
            id=found.group("id"), kind=_LETTERS[found.group("letter")]
        )
    return None
