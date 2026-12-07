from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection
    from datetime import datetime

    from app.modules.media.domain.media_asset import (
        MediaAsset,
        MediaStatus,
        StoredOriginal,
    )
    from app.shared_kernel.content_filter import ContentFilter


class MediaAssetRepository(Protocol):
    """Access to media asset records, independent of storage backend."""

    async def add(self, asset: MediaAsset) -> None:
        """Persist a new media asset."""
        ...

    async def save(self, asset: MediaAsset) -> None:
        """Persist changes to an existing media asset."""
        ...

    async def get(
        self, asset_id: uuid.UUID, *, scope: ContentFilter
    ) -> MediaAsset | None:
        """Return the asset with `asset_id`, or `None` if missing or unseen."""
        ...

    async def list_expired(
        self,
        *,
        status: MediaStatus,
        before: datetime,
        scope: ContentFilter,
        limit: int | None = None,
    ) -> list[MediaAsset]:
        """Return assets in `scope` and `status` last updated before `before`.

        Oldest first, so a caller that deletes what it receives and asks again makes
        progress; `limit` bounds one batch.
        """
        ...

    async def list_by_status(
        self, *, status: MediaStatus, scope: ContentFilter
    ) -> list[MediaAsset]:
        """Return all assets in `scope` that are in `status`."""
        ...

    async def list_originals(self, *, scope: ContentFilter) -> list[StoredOriginal]:
        """Return the stored original of every asset in `scope`, in any status.

        Reads only the columns `StoredOriginal` names, so it works on a database
        a pending migration has not yet brought up to date.
        """
        ...

    async def delete(self, asset_id: uuid.UUID) -> None:
        """Hard-delete the asset record."""
        ...

    async def source_providers(self) -> frozenset[str]:
        """Return the keys of the sources any kept picture came from, for any owner.

        System-level and unscoped: it says only that a source has kept files, so
        that its credit is shown while they exist.
        """
        ...

    async def existing_ids(self, asset_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
        """Return which of `asset_ids` have a row, for any owner.

        System-level and unscoped; the stray-file sweep asks it about stored files.
        """
        ...

    async def claim_orphaned(
        self, owner_id: uuid.UUID, *, legacy_owner_ids: frozenset[uuid.UUID]
    ) -> int:
        """Give `owner_id` every asset with no owner or a legacy owner.

        System-level and unscoped, deleted rows included. Returns the count.
        """
        ...
