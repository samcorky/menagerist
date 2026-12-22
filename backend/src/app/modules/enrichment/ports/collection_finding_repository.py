from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid

    from app.modules.enrichment.domain.collection_finding import CollectionFinding
    from app.shared_kernel.content_filter import ContentFilter


class CollectionFindingRepository(Protocol):
    """Access to what scans found, independent of storage backend."""

    async def add(self, finding: CollectionFinding) -> None:
        """Keep a new finding."""
        ...

    async def save(self, finding: CollectionFinding) -> None:
        """Store a changed finding."""
        ...

    async def remove(self, finding: CollectionFinding) -> None:
        """Delete a finding, as when the gap it named is closed."""
        ...

    async def get(
        self, finding_id: uuid.UUID, *, scope: ContentFilter
    ) -> CollectionFinding | None:
        """Return one finding, or `None`."""
        ...

    async def get_by_key(
        self,
        provider: str,
        hub_kind: str,
        hub_id: str,
        work_kind: str,
        *,
        scope: ContentFilter,
    ) -> CollectionFinding | None:
        """Return the finding for one hub and kind of work, or `None`."""
        ...

    async def list_all(
        self, *, dismissed: bool, scope: ContentFilter
    ) -> list[CollectionFinding]:
        """Return the findings set aside or not, the most missing first."""
        ...
