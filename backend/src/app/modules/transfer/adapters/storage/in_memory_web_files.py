"""Web addresses answered from memory, for tests and an instance that is offline."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.modules.transfer.ports.web_files import WebFile

UNREADABLE = "that address couldn't be read just now"


class InMemoryWebFiles:
    """Answers the addresses it was given, and cannot read any other."""

    def __init__(self) -> None:
        """Start with no addresses."""
        self._served: dict[str, WebFile | str] = {}
        self.asked: list[str] = []

    def serve(self, url: str, answer: WebFile | str) -> None:
        """Answer `url` with a file, or with why it cannot be had."""
        self._served[url] = answer

    async def fetch(self, url: str) -> WebFile | str:
        """Return what `url` was given, or that it cannot be read."""
        self.asked.append(url)
        return self._served.get(url, UNREADABLE)
