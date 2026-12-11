"""Fields a review proposes adding to one item, for a value that has nowhere to go."""

from dataclasses import dataclass
from typing import Final

from app.modules.enrichment.domain.conversion import TargetKind, convert

MAX_LABEL_LENGTH: Final = 100
_MAX_LINE: Final = 150
_LINES: Final = (TargetKind.LONGTEXT, TargetKind.TEXT)
_WORDS: Final = (
    TargetKind.URL,
    TargetKind.DATE,
    TargetKind.PARTIAL_DATE,
    TargetKind.NUMBER,
    TargetKind.TEXT,
    TargetKind.LONGTEXT,
)
_NUMBERS: Final = (TargetKind.NUMBER, TargetKind.TEXT, TargetKind.PARTIAL_DATE)
_SEVERAL: Final = (TargetKind.ORDERED_LIST, TargetKind.TEXT, TargetKind.LONGTEXT)


@dataclass(frozen=True, kw_only=True)
class NewField:
    """A field to add to the item: its key, its name and the kind of value it holds."""

    key: str
    label: str
    kind: TargetKind


_PLACES: Final = (TargetKind.LOCATION, TargetKind.TEXT)


def _preferred(value: object) -> tuple[TargetKind, ...]:
    if isinstance(value, dict):
        return _PLACES
    if isinstance(value, list):
        return _SEVERAL
    if isinstance(value, int | float) and not isinstance(value, bool):
        return _NUMBERS
    if not isinstance(value, str):
        return ()
    long = "\n" in value.strip() or len(value) > _MAX_LINE
    if long and convert(value, TargetKind.URL) is None:
        return _LINES
    return _WORDS


def suggested_kinds(value: object) -> tuple[TargetKind, ...]:
    """Return the kinds of new field that could hold `value`, the best first.

    A web address is kept as one, a date as a date and so on; text of several lines,
    or longer than a line, as long text.
    """
    return tuple(k for k in _preferred(value) if convert(value, k) is not None)
