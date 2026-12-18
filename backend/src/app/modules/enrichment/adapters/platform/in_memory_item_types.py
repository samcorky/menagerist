from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection, Sequence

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

    async def lineages(
        self, item_ids: Sequence[uuid.UUID], *, scope: ContentFilter
    ) -> dict[uuid.UUID, tuple[uuid.UUID, ...]]:
        """Return each seen item's type id and its parent's."""
        found: dict[uuid.UUID, tuple[uuid.UUID, ...]] = {}
        for item_id in item_ids:
            item = await self.of_item(item_id, scope=scope)
            if item is not None and item.type is not None:
                above = (item.type.parent_id,) if item.type.parent_id else ()
                found[item_id] = (item.type.id, *above)
        return found

    async def of_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> ItemType | None:
        """Return the item's type, or `None` if the item cannot be seen."""
        found = self._items.get(item_id)
        return found[1] if found and scope.covers(found[0]) else None

    async def owned_items_of(
        self, type_ids: Collection[uuid.UUID], *, scope: ContentFilter
    ) -> list[tuple[uuid.UUID, uuid.UUID]]:
        """Return each seen item whose type, or its parent, is one of `type_ids`."""
        wanted = set(type_ids)
        found = [
            (owner_id, item_id)
            for item_id, (owner_id, item) in self._items.items()
            if scope.covers(owner_id)
            and item.type is not None
            and (item.type.id in wanted or item.type.parent_id in wanted)
        ]
        return sorted(found, key=lambda pair: pair[1])
