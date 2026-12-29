from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid

    from app.modules.media.ports.item_links import ItemLink
    from app.shared_kernel.content_filter import ContentFilter


class InMemoryItemLinks:
    """Item links held in memory, by item and field, each with its owner."""

    def __init__(self) -> None:
        self.links: dict[tuple[uuid.UUID, str], tuple[uuid.UUID, ItemLink]] = {}

    def add(
        self, owner_id: uuid.UUID, item_id: uuid.UUID, field: str, link: ItemLink
    ) -> None:
        """Hold `link` as `field` of `owner_id`'s item."""
        self.links[(item_id, field)] = (owner_id, link)

    async def link(
        self, item_id: uuid.UUID, field: str, *, scope: ContentFilter
    ) -> ItemLink | None:
        """The link, if its owner is inside `scope`."""
        held = self.links.get((item_id, field))
        if held is None or not scope.covers(held[0]):
            return None
        return held[1]
