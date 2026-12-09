from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid

    from app.modules.enrichment.domain.rejected_match import RejectedMatch
    from app.shared_kernel.content_filter import ContentFilter


class InMemoryRejectedMatchRepository:
    """Dict-backed `RejectedMatchRepository` for tests."""

    def __init__(self) -> None:
        self._rejections: dict[uuid.UUID, RejectedMatch] = {}

    async def add(self, rejection: RejectedMatch) -> None:
        """Keep a rejection; ruling out the same record again changes nothing."""
        if not any(
            (other.owner_id, other.item_id, other.provider, other.external_id)
            == (
                rejection.owner_id,
                rejection.item_id,
                rejection.provider,
                rejection.external_id,
            )
            for other in self._rejections.values()
        ):
            self._rejections[rejection.id] = rejection

    async def remove(self, rejection: RejectedMatch) -> None:
        """Delete a rejection."""
        self._rejections.pop(rejection.id, None)

    async def purge_for_item(self, item_id: uuid.UUID) -> None:
        """Delete every rejection of an item that is being hard-deleted."""
        self._rejections = {
            key: value
            for key, value in self._rejections.items()
            if value.item_id != item_id
        }

    async def get(
        self,
        item_id: uuid.UUID,
        provider: str,
        external_id: str,
        *,
        scope: ContentFilter,
    ) -> RejectedMatch | None:
        """Return the rejection of one record for an item, or `None`."""
        return next(
            (
                r
                for r in self._rejections.values()
                if (r.item_id, r.provider, r.external_id)
                == (item_id, provider, external_id)
                and scope.covers(r.owner_id)
            ),
            None,
        )

    async def list_for_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> list[RejectedMatch]:
        """Return every record ruled out for the item, newest first."""
        found = [
            r
            for r in self._rejections.values()
            if r.item_id == item_id and scope.covers(r.owner_id)
        ]
        return sorted(found, key=lambda r: r.id, reverse=True)
