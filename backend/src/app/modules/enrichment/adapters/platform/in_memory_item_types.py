from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid

    from app.modules.enrichment.ports.item_types import ItemType, TypeRef
    from app.shared_kernel.content_filter import ContentFilter


class InMemoryItemTypes:
    """Dict-backed `ItemTypes` for tests: types and items are set up by hand."""

    def __init__(self) -> None:
        self._types: dict[uuid.UUID, tuple[uuid.UUID, TypeRef]] = {}
        self._items: dict[uuid.UUID, tuple[uuid.UUID, ItemType]] = {}

    def add_type(self, owner_id: uuid.UUID, type_ref: TypeRef) -> None:
        """Make `owner_id`'s `type_ref` visible."""
        self._types[type_ref.id] = (owner_id, type_ref)

    def add_item(
        self, owner_id: uuid.UUID, item_id: uuid.UUID, item_type: ItemType
    ) -> None:
        """Make `owner_id`'s item visible, with its type."""
        self._items[item_id] = (owner_id, item_type)

    async def get(self, type_id: uuid.UUID, *, scope: ContentFilter) -> TypeRef | None:
        """Return the type, or `None` if unknown or not in `scope`."""
        found = self._types.get(type_id)
        return found[1] if found and scope.covers(found[0]) else None

    async def of_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> ItemType | None:
        """Return the item's type, or `None` if the item cannot be seen."""
        found = self._items.get(item_id)
        return found[1] if found and scope.covers(found[0]) else None
