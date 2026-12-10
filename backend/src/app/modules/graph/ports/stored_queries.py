from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable

    from app.shared_kernel.content_filter import ContentFilter


class StoredQueries(Protocol):
    """The searches another module keeps: smart collections and their totals."""

    async def rewrite(
        self, change: Callable[[Any], Any], *, scope: ContentFilter
    ) -> None:
        """Replace each stored search in `scope` with what `change` returns for it.

        Deleted collections included. One `change` leaves alone is not written.
        """
        ...
