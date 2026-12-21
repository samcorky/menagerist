from typing import TYPE_CHECKING

import structlog
from sqlalchemy import delete, select

from app.modules.media.adapters.persistence.models import MediaAssetModel
from app.modules.media.domain.media_asset import MediaAsset, MediaStatus, StoredOriginal
from app.platform.orm_mixins import claim_rows, owned_by

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection
    from datetime import datetime

    from sqlalchemy import Select
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()


def asset_to_domain(model: MediaAssetModel) -> MediaAsset:
    """Convert an ORM row into the domain entity."""
    return MediaAsset(
        id=model.id,
        owner_id=model.owner_id,
        filename=model.filename,
        content_type=model.content_type,
        size=model.size,
        sha256=model.sha256,
        status=MediaStatus(model.status),
        has_thumbnail=model.has_thumbnail,
        thumbnail_sha256=model.thumbnail_sha256,
        source_provider=model.source_provider,
        source_ref=model.source_ref,
        thumbnail_width=model.thumbnail_width,
        thumbnail_height=model.thumbnail_height,
        thumbnail_sizes=tuple(model.thumbnail_sizes),
        position=(
            (model.position_lat, model.position_lon)
            if model.position_lat is not None and model.position_lon is not None
            else None
        ),
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _to_model(asset: MediaAsset) -> MediaAssetModel:
    """Convert a domain entity into its ORM row."""
    return MediaAssetModel(
        id=asset.id,
        owner_id=asset.owner_id,
        filename=asset.filename,
        content_type=asset.content_type,
        size=asset.size,
        sha256=asset.sha256,
        status=asset.status.value,
        has_thumbnail=asset.has_thumbnail,
        thumbnail_sha256=asset.thumbnail_sha256,
        source_provider=asset.source_provider,
        source_ref=asset.source_ref,
        thumbnail_width=asset.thumbnail_width,
        thumbnail_height=asset.thumbnail_height,
        thumbnail_sizes=list(asset.thumbnail_sizes),
        position_lat=asset.position[0] if asset.position else None,
        position_lon=asset.position[1] if asset.position else None,
        created_at=asset.created_at,
        updated_at=asset.updated_at,
    )


def _scoped(
    stmt: Select[MediaAssetModel], scope: ContentFilter
) -> Select[MediaAssetModel]:
    """Restrict a media asset select to the rows inside `scope`."""
    return stmt.where(owned_by(MediaAssetModel, scope.user_id))


class SqlAlchemyMediaAssetRepository:
    """Postgres-backed `MediaAssetRepository`, scoped to a single session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, asset: MediaAsset) -> None:
        """Persist a new media asset."""
        logger.debug("adding media asset", asset_id=asset.id)
        self._session.add(_to_model(asset))
        await self._session.flush()

    async def save(self, asset: MediaAsset) -> None:
        """Persist changes to an existing media asset."""
        logger.debug("saving media asset", asset_id=asset.id)
        await self._session.merge(_to_model(asset))
        await self._session.flush()

    async def get(
        self, asset_id: uuid.UUID, *, scope: ContentFilter
    ) -> MediaAsset | None:
        """Return the asset with `asset_id`, or `None` if missing or unseen."""
        logger.debug("fetching media asset", asset_id=asset_id)
        stmt = _scoped(
            select(MediaAssetModel).where(MediaAssetModel.id == asset_id), scope
        )
        model = (await self._session.execute(stmt)).scalar_one_or_none()
        return None if model is None else asset_to_domain(model)

    async def list_expired(
        self,
        *,
        status: MediaStatus,
        before: datetime,
        scope: ContentFilter,
        limit: int | None = None,
    ) -> list[MediaAsset]:
        """Return assets in `scope` and `status` last updated before `before`."""
        logger.debug("listing expired media assets", status=status.value, limit=limit)
        stmt = _scoped(
            select(MediaAssetModel)
            .where(
                MediaAssetModel.status == status.value,
                MediaAssetModel.updated_at < before,
            )
            .order_by(MediaAssetModel.updated_at, MediaAssetModel.id),
            scope,
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        result = await self._session.execute(stmt)
        return [asset_to_domain(m) for m in result.scalars()]

    async def existing_ids(self, asset_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
        """Return which of `asset_ids` have a row, for any owner."""
        if not asset_ids:
            return set()
        logger.debug("checking which media assets exist", count=len(asset_ids))
        result = await self._session.execute(
            select(MediaAssetModel.id).where(MediaAssetModel.id.in_(asset_ids))
        )
        return set(result.scalars())

    async def list_by_status(
        self, *, status: MediaStatus, scope: ContentFilter
    ) -> list[MediaAsset]:
        """Return all assets in `scope` that are in `status`."""
        logger.debug("listing media assets by status", status=status.value)
        stmt = _scoped(
            select(MediaAssetModel).where(MediaAssetModel.status == status.value),
            scope,
        )
        result = await self._session.execute(stmt)
        return [asset_to_domain(m) for m in result.scalars()]

    async def source_providers(self) -> frozenset[str]:
        """Return the keys of the sources any kept picture came from."""
        result = await self._session.execute(
            select(MediaAssetModel.source_provider)
            .where(MediaAssetModel.source_provider.is_not(None))
            .distinct()
        )
        return frozenset(row for row in result.scalars() if row)

    async def list_originals(self, *, scope: ContentFilter) -> list[StoredOriginal]:
        """Return the stored original of every asset in `scope`, in any status."""
        logger.debug("listing stored media originals")
        # Named columns, not the whole row: a pre-migration backup runs this against
        # a database that may not have the newest columns yet.
        stmt = (
            select(
                MediaAssetModel.id,
                MediaAssetModel.status,
                MediaAssetModel.size,
                MediaAssetModel.sha256,
            )
            .where(owned_by(MediaAssetModel, scope.user_id))
            .order_by(MediaAssetModel.id)
        )
        result = await self._session.execute(stmt)
        return [
            StoredOriginal(
                asset_id=row.id,
                status=MediaStatus(row.status),
                size=row.size,
                sha256=row.sha256,
            )
            for row in result
        ]

    async def delete(self, asset_id: uuid.UUID) -> None:
        """Hard-delete the asset record."""
        logger.debug("deleting media asset", asset_id=asset_id)
        await self._session.execute(
            delete(MediaAssetModel).where(MediaAssetModel.id == asset_id)
        )
        await self._session.flush()

    async def claim_orphaned(
        self, owner_id: uuid.UUID, *, legacy_owner_ids: frozenset[uuid.UUID]
    ) -> int:
        """Give `owner_id` every asset with no owner or a legacy owner."""
        return await claim_rows(
            self._session, MediaAssetModel, owner_id, legacy_owner_ids
        )
