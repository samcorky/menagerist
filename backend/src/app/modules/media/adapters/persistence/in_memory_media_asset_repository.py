from typing import TYPE_CHECKING

from app.modules.media.domain.media_asset import StoredOriginal

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection
    from datetime import datetime

    from app.modules.media.domain.media_asset import MediaAsset, MediaStatus
    from app.shared_kernel.content_filter import ContentFilter


class InMemoryMediaAssetRepository:
    """Dict-backed `MediaAssetRepository` for tests."""

    def __init__(self) -> None:
        self._assets: dict[uuid.UUID, MediaAsset] = {}

    def owner_of(self, asset_id: uuid.UUID) -> uuid.UUID | None:
        """Return the stored asset's owner, or `None` if absent or unowned."""
        found = self._assets.get(asset_id)
        return None if found is None else found.owner_id

    def peek(self, asset_id: uuid.UUID) -> MediaAsset | None:
        """Return the stored asset, unscoped (for the attachment twin)."""
        return self._assets.get(asset_id)

    async def add(self, asset: MediaAsset) -> None:
        """Persist a new media asset."""
        self._assets[asset.id] = asset

    async def save(self, asset: MediaAsset) -> None:
        """Persist changes to an existing media asset."""
        self._assets[asset.id] = asset

    async def get(
        self, asset_id: uuid.UUID, *, scope: ContentFilter
    ) -> MediaAsset | None:
        """Return the asset with `asset_id`, or `None` if missing or unseen."""
        found = self._assets.get(asset_id)
        return found if found is not None and scope.covers(found.owner_id) else None

    async def list_expired(
        self,
        *,
        status: MediaStatus,
        before: datetime,
        scope: ContentFilter,
        limit: int | None = None,
    ) -> list[MediaAsset]:
        """Return assets in `scope` and `status` last updated before `before`."""
        expired = sorted(
            (
                a
                for a in self._assets.values()
                if a.status is status
                and a.updated_at < before
                and scope.covers(a.owner_id)
            ),
            key=lambda a: a.updated_at,
        )
        return expired if limit is None else expired[:limit]

    async def existing_ids(self, asset_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
        """Return which of `asset_ids` have a row, for any owner."""
        return {asset_id for asset_id in asset_ids if asset_id in self._assets}

    async def list_by_status(
        self, *, status: MediaStatus, scope: ContentFilter
    ) -> list[MediaAsset]:
        """Return all assets in `scope` that are in `status`."""
        return [
            a
            for a in self._assets.values()
            if a.status is status and scope.covers(a.owner_id)
        ]

    async def list_originals(self, *, scope: ContentFilter) -> list[StoredOriginal]:
        """Return the stored original of every asset in `scope`, in any status."""
        return [
            StoredOriginal(asset_id=a.id, status=a.status, size=a.size, sha256=a.sha256)
            for a in sorted(self._assets.values(), key=lambda a: a.id)
            if scope.covers(a.owner_id)
        ]

    async def source_providers(self) -> frozenset[str]:
        """Return the keys of the sources any kept picture came from."""
        return frozenset(
            a.source_provider for a in self._assets.values() if a.source_provider
        )

    async def delete(self, asset_id: uuid.UUID) -> None:
        """Hard-delete the asset record."""
        self._assets.pop(asset_id, None)

    async def claim_orphaned(
        self, owner_id: uuid.UUID, *, legacy_owner_ids: frozenset[uuid.UUID]
    ) -> int:
        """Give `owner_id` every asset with no owner or a legacy owner."""
        claimed = [
            row
            for row in self._assets.values()
            if row.owner_id is None or row.owner_id in legacy_owner_ids
        ]
        for row in claimed:
            row.owner_id = owner_id
        return len(claimed)
