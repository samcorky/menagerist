from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid

    from app.modules.enrichment.domain.rejected_match import RejectedMatch
    from app.shared_kernel.content_filter import ContentFilter


class RejectedMatchRepository(Protocol):
    """Access to the records ruled out for items, independent of storage backend."""

    async def add(self, rejection: RejectedMatch) -> None:
        """Keep a rejection; ruling out the same record again changes nothing."""
        ...

    async def remove(self, rejection: RejectedMatch) -> None:
        """Delete a rejection, so the record may be offered again."""
        ...

    async def purge_for_item(self, item_id: uuid.UUID) -> None:
        """Delete every rejection of an item that is being hard-deleted."""
        ...

    async def get(
        self,
        item_id: uuid.UUID,
        provider: str,
        external_id: str,
        *,
        scope: ContentFilter,
    ) -> RejectedMatch | None:
        """Return the rejection of one record for an item, or `None`."""
        ...

    async def list_for_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> list[RejectedMatch]:
        """Return every record ruled out for the item, newest first."""
        ...
