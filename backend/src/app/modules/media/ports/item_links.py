from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid

    from app.shared_kernel.content_filter import ContentFilter


@dataclass(frozen=True, kw_only=True)
class ItemLink:
    """The address an item's link field holds, and what to call a file kept from it."""

    url: str
    # The item's name and the field's label, such as `LM317T Datasheet`.
    name: str


class ItemLinks(Protocol):
    """Reads the address in one of an item's link fields, from the graph."""

    async def link(
        self, item_id: uuid.UUID, field: str, *, scope: ContentFilter
    ) -> ItemLink | None:
        """The address in `field`, or None.

        None when the item is not inside `scope`, `field` is not a link field of it,
        or the field holds no web address.
        """
        ...
