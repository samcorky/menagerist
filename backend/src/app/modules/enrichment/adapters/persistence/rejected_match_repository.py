from typing import TYPE_CHECKING

import structlog
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from app.modules.enrichment.adapters.persistence.models import RejectedMatchModel
from app.modules.enrichment.domain.rejected_match import RejectedMatch
from app.platform.orm_mixins import owned_by

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()


def _to_domain(model: RejectedMatchModel) -> RejectedMatch:
    return RejectedMatch(
        id=model.id,
        owner_id=model.owner_id,
        item_id=model.item_id,
        provider=model.provider,
        kind=model.kind,
        external_id=model.external_id,
        title=model.title,
        detail=model.detail,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


class SqlAlchemyRejectedMatchRepository:
    """Postgres-backed `RejectedMatchRepository`, scoped to one session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, rejection: RejectedMatch) -> None:
        """Keep a rejection; ruling out the same record again changes nothing."""
        logger.debug("adding rejected match", rejection_id=rejection.id)
        statement = (
            insert(RejectedMatchModel)
            .values(
                id=rejection.id,
                owner_id=rejection.owner_id,
                item_id=rejection.item_id,
                provider=rejection.provider,
                kind=rejection.kind,
                external_id=rejection.external_id,
                title=rejection.title,
                detail=rejection.detail,
                created_at=rejection.created_at,
                updated_at=rejection.updated_at,
            )
            .on_conflict_do_nothing()
        )
        await self._session.execute(statement)

    async def remove(self, rejection: RejectedMatch) -> None:
        """Delete a rejection."""
        logger.debug("removing rejected match", rejection_id=rejection.id)
        await self._session.execute(
            delete(RejectedMatchModel).where(RejectedMatchModel.id == rejection.id)
        )

    async def purge_for_item(self, item_id: uuid.UUID) -> None:
        """Delete every rejection of an item that is being hard-deleted."""
        await self._session.execute(
            delete(RejectedMatchModel).where(RejectedMatchModel.item_id == item_id)
        )

    async def get(
        self,
        item_id: uuid.UUID,
        provider: str,
        external_id: str,
        *,
        scope: ContentFilter,
    ) -> RejectedMatch | None:
        """Return the rejection of one record for an item, or `None`."""
        statement = (
            select(RejectedMatchModel)
            .where(
                RejectedMatchModel.item_id == item_id,
                RejectedMatchModel.provider == provider,
                RejectedMatchModel.external_id == external_id,
                owned_by(RejectedMatchModel, scope.user_id),
            )
            .limit(1)
        )
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else _to_domain(model)

    async def list_for_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> list[RejectedMatch]:
        """Return every record ruled out for the item, newest first."""
        statement = (
            select(RejectedMatchModel)
            .where(
                RejectedMatchModel.item_id == item_id,
                owned_by(RejectedMatchModel, scope.user_id),
            )
            .order_by(RejectedMatchModel.id.desc())
        )
        return [
            _to_domain(m) for m in (await self._session.execute(statement)).scalars()
        ]
