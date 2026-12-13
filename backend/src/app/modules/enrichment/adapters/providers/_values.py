"""Reading values out of a source's JSON reply, shared by the real providers.

A reply is outside data: each reader returns an empty value for anything of the wrong
shape rather than raising, so one odd field never fails a whole lookup.
"""

from dataclasses import replace
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from app.modules.enrichment.domain.provider import Candidate
    from app.shared_kernel.outbound_http import OutboundResponse

# The pictures a source may serve: no vector images, which can carry script.
PICTURE_TYPES: Final = frozenset({"image/jpeg", "image/png", "image/gif"})
MAX_PICTURE_BYTES: Final = 1_048_576
# A picture a person chooses to keep is larger than one shown in a list.
MAX_LARGE_PICTURE_BYTES: Final = 5_242_880
# How much of a description a search result shows.
_LINE_LENGTH: Final = 160


def strings(value: object) -> list[str]:
    """The non-empty strings in a list; anything else is an empty list."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item]


def first_string(value: object) -> str | None:
    """The first non-empty string in a list, or None."""
    found = strings(value)
    return found[0] if found else None


def whole_number(value: object) -> int | None:
    """The value when it is an integer (not a boolean), otherwise None."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def string_or_none(value: object) -> str | None:
    """The value when it is a non-empty string, otherwise None."""
    return value if isinstance(value, str) and value else None


def picture_type(response: OutboundResponse) -> str | None:
    """The reply's content type when it is one of `PICTURE_TYPES`, otherwise None."""
    kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
    return kind if kind in PICTURE_TYPES else None


def year_of(date: object) -> int | None:
    """The year a `YYYY-MM-DD` date starts with, or None."""
    value = string_or_none(date)
    return int(value[:4]) if value and value[:4].isdigit() else None


def shorten(value: object, length: int = _LINE_LENGTH) -> str | None:
    """A long text on one line, cut at a word boundary with an ellipsis."""
    value = string_or_none(value)
    if value is None:
        return None
    value = " ".join(value.split())
    if len(value) <= length:
        return value
    return value[:length].rsplit(" ", 1)[0].rstrip(",.;: ") + "…"


def without_summary(candidate: Candidate, summary: str | None) -> Candidate:
    """`candidate` less its cut-short summary, for a page that shows it whole."""
    cut = shorten(summary)
    return replace(candidate, details=tuple(d for d in candidate.details if d != cut))
