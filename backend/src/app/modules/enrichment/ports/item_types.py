import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from app.shared_kernel.content_filter import ContentFilter


@dataclass(frozen=True, kw_only=True)
class TypeRef:
    """An item type as enrichment needs it: where it sits and which fields it has.

    `field_keys` are the live fields items of the type use, its parent's included, so
    a mapping can be checked against them.
    """

    id: uuid.UUID
    slug: str
    parent_id: uuid.UUID | None
    field_keys: frozenset[str]
    # Whether enriching in one go also keeps a source's picture as the cover.
    enrich_pictures: bool = False


@dataclass(frozen=True, kw_only=True)
class ItemType:
    """The type of one item; `type` is `None` for an item with no type."""

    type: TypeRef | None


class ItemTypes(Protocol):
    """Enrichment's read-only view of item types and the type each item has."""

    async def get(self, type_id: uuid.UUID, *, scope: ContentFilter) -> TypeRef | None:
        """Return the type, or `None` if it is missing, deleted or not in `scope`."""
        ...

    async def lineages(
        self, item_ids: Sequence[uuid.UUID], *, scope: ContentFilter
    ) -> dict[uuid.UUID, tuple[uuid.UUID, ...]]:
        """Return each item's type id and its parent's, nearest first.

        One read for many items; an item with no type, or that cannot be seen, is
        left out.
        """
        ...

    async def of_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> ItemType | None:
        """Return the type of the item, or `None` if the item cannot be seen."""
        ...

    async def owned_items_of(
        self, type_ids: Collection[uuid.UUID], *, scope: ContentFilter
    ) -> list[tuple[uuid.UUID, uuid.UUID]]:
        """Return each owner and item whose type is one of these or a subtype of one.

        Every owner in `scope`, by item id, for a pass that works through people's
        items without a request of theirs.
        """
        ...
