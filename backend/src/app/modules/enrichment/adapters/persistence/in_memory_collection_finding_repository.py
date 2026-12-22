from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid

    from app.modules.enrichment.domain.collection_finding import CollectionFinding
    from app.shared_kernel.content_filter import ContentFilter


class InMemoryCollectionFindingRepository:
    """Dict-backed `CollectionFindingRepository` for tests."""

    def __init__(self) -> None:
        self._findings: dict[uuid.UUID, CollectionFinding] = {}

    async def add(self, finding: CollectionFinding) -> None:
        """Keep a new finding."""
        self._findings[finding.id] = finding

    async def save(self, finding: CollectionFinding) -> None:
        """Store a changed finding; one that is gone stays gone."""
        if finding.id in self._findings:
            self._findings[finding.id] = finding

    async def remove(self, finding: CollectionFinding) -> None:
        """Delete a finding."""
        self._findings.pop(finding.id, None)

    async def get(
        self, finding_id: uuid.UUID, *, scope: ContentFilter
    ) -> CollectionFinding | None:
        """Return one finding, or `None`."""
        found = self._findings.get(finding_id)
        return found if found is not None and scope.covers(found.owner_id) else None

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
        key = (provider, hub_kind, hub_id, work_kind)
        return next(
            (
                f
                for f in self._findings.values()
                if f.key == key and scope.covers(f.owner_id)
            ),
            None,
        )

    async def list_all(
        self, *, dismissed: bool, scope: ContentFilter
    ) -> list[CollectionFinding]:
        """Return the findings set aside or not, the most missing first."""
        found = [
            f
            for f in self._findings.values()
            if f.is_dismissed is dismissed and scope.covers(f.owner_id)
        ]
        return sorted(found, key=lambda f: (f.have - f.total, -f.have, f.id))
