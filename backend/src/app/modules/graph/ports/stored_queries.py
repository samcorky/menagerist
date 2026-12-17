from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable

    from app.shared_kernel.content_filter import ContentFilter


class StoredQueries(Protocol):
    """The searches another module keeps: smart collections and their totals."""

    async def rewrite(
        self,
        change: Callable[[Any], Any],
        *,
        scope: ContentFilter,
        connection_change: Callable[[Any], Any] | None = None,
    ) -> None:
        """Replace each stored search in `scope` with what `change` returns for it.

        A search over connections is changed by `connection_change` instead, and
        left alone without one, because its conditions mean different things.
        Deleted collections included. One that is left alone is not written.
        """
        ...
