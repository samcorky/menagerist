from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection

    from app.shared_kernel.content_filter import ContentFilter


class ItemConnections(Protocol):
    """Enrichment's read-only view of the connections between items."""

    async def connected(
        self,
        item_id: uuid.UUID,
        among: Collection[uuid.UUID],
        *,
        scope: ContentFilter,
    ) -> set[uuid.UUID]:
        """Return which of `among` the item is connected to, in either direction."""
        ...
