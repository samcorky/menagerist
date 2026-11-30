from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid

    from app.modules.enrichment.domain.review import ItemSnapshot
    from app.shared_kernel.content_filter import ContentFilter


class ItemFields(Protocol):
    """Enrichment's view of an item's values and of the fields it can fill."""

    async def get(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> ItemSnapshot | None:
        """Return the item, or `None` if it is missing, deleted or not in `scope`."""
        ...
