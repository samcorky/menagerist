"""Fetching a file a CSV cell gives the web address of."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True, kw_only=True)
class WebFile:
    """A fetched file: what its reply said it is, its name, and its bytes."""

    content_type: str
    filename: str
    body: bytes


class WebFiles(Protocol):
    """Fetches files from the public internet for an import."""

    async def fetch(self, url: str) -> WebFile | str:
        """Return the file at `url`, or why not, in the person's words."""
        ...
