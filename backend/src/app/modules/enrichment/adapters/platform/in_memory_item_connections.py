from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection

    from app.shared_kernel.content_filter import ContentFilter


class InMemoryItemConnections:
    """Set-backed `ItemConnections` for tests: connections are made by hand."""

    def __init__(self) -> None:
        self._pairs: set[frozenset[uuid.UUID]] = set()

    def connect(self, one: uuid.UUID, other: uuid.UUID) -> None:
        """Connect two items."""
        self._pairs.add(frozenset((one, other)))

    async def connected(
        self,
        item_id: uuid.UUID,
        among: Collection[uuid.UUID],
        *,
        scope: ContentFilter,
    ) -> set[uuid.UUID]:
        """Return which of `among` are connected to the item."""
        return {other for other in among if frozenset((item_id, other)) in self._pairs}
