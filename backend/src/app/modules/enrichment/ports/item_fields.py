from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    from app.modules.enrichment.domain.review import ItemChanges, ItemSnapshot
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter


class ItemValues(Protocol):
    """Enrichment's read-only view of an item's values and fields."""

    async def get(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> ItemSnapshot | None:
        """Return the item, or `None` if it is missing, deleted or not in `scope`."""
        ...


class ItemFields(ItemValues, Protocol):
    """`ItemValues`, and writing the values enrichment fills."""

    async def may_add_type_choices(self, actor: Actor) -> bool:
        """Whether `actor` may add a choice to a field of an item type."""
        ...

    async def write(
        self,
        item_id: uuid.UUID,
        changes: ItemChanges,
        *,
        expected_version: datetime,
        actor: Actor,
    ) -> ItemSnapshot:
        """Write `changes` to the item and return it as it now is.

        Raises:
            StaleVersionError: If the item's version is not `expected_version`,
                so it changed since it was read; nothing is written.
        """
        ...
