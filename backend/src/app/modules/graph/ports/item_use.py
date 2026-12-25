from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection

    from app.shared_kernel.content_filter import ContentFilter


class ItemUse(Protocol):
    """What other modules hold about items and connections.

    Undoing an import asks, so as not to take away an item someone has put to use.
    """

    async def collected(self, *, scope: ContentFilter) -> set[uuid.UUID]:
        """The items on any live collection in `scope` that a person fills by hand."""
        ...

    async def files(
        self,
        target_ids: Collection[uuid.UUID],
        *,
        scope: ContentFilter,
        on_connections: bool = False,
    ) -> set[tuple[uuid.UUID, uuid.UUID]]:
        """Each item (or connection) of `target_ids` with the id of a file on it."""
        ...
