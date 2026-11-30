from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid

    from app.modules.enrichment.domain.review import ItemSnapshot
    from app.shared_kernel.content_filter import ContentFilter


class InMemoryItemFields:
    """Dict-backed `ItemFields` for tests: items are set up by hand."""

    def __init__(self) -> None:
        self._items: dict[uuid.UUID, tuple[uuid.UUID, ItemSnapshot]] = {}

    def add(
        self, owner_id: uuid.UUID, item_id: uuid.UUID, snapshot: ItemSnapshot
    ) -> None:
        """Make `owner_id`'s item visible, as `snapshot`."""
        self._items[item_id] = (owner_id, snapshot)

    async def get(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> ItemSnapshot | None:
        """Return the item, or `None` if unknown or not in `scope`."""
        found = self._items.get(item_id)
        return found[1] if found and scope.covers(found[0]) else None
