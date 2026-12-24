"""An item's link to a record as it stood at one moment, to compare and put back."""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True, kw_only=True)
class LinkState:
    """An item's link to a record as it stood at one moment."""

    kind: str
    external_id: str
    fields: dict[str, str]
    fetched_at: datetime
    identifiers: tuple[str, ...] = ()
    image: str | None = None
    given: dict[str, list[str]] = field(default_factory=dict)
    own_mapping: dict[str, str] = field(default_factory=dict)
    targets: dict[str, str] = field(default_factory=dict)
