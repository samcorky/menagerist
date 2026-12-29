from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, kw_only=True)
class SniffedType:
    """What a file's first bytes say it is."""

    content_type: str
    extension: str


class ContentSniffer(Protocol):
    """Tells a file's type from its first bytes, never from its name or address."""

    def sniff(self, head: bytes) -> SniffedType | None:
        """The type `head` begins, or None when it is no file type known."""
        ...
