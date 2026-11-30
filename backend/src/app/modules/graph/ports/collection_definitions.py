import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from app.shared_kernel.content_filter import ContentFilter


@dataclass(frozen=True, kw_only=True)
class CollectionDefinition:
    """What a collection is: a smart one's stored search, or manual (None)."""

    definition: Mapping[str, Any] | None


@dataclass(frozen=True, kw_only=True)
class SmartCollection:
    """A smart collection: its id and its stored search."""

    id: uuid.UUID
    definition: Mapping[str, Any]


class CollectionDefinitions(Protocol):
    """Read a collection's kind and stored search, owned by another module."""

    async def get(
        self, collection_id: uuid.UUID, scope: ContentFilter
    ) -> CollectionDefinition | None:
        """Return the collection, or None if it is not live and visible in `scope`.

        Missing, deleted and someone else's collections are all None.
        """
        ...

    async def list_smart(self, scope: ContentFilter) -> list[SmartCollection]:
        """Return every live smart collection visible in `scope`, ordered by id.

        Manual collections are not listed: "every collection" reaches them without
        looking each one up.
        """
        ...
