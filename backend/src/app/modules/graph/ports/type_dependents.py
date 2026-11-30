from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid


class TypeDependents(Protocol):
    """Remove what other modules hold about an item type that is being purged."""

    async def purge_for_type(self, type_id: uuid.UUID) -> None:
        """Hard-delete what other modules keep for the item type. Safe to repeat."""
        ...
