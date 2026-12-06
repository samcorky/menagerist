from typing import TYPE_CHECKING

import structlog
from sqlalchemy import delete, select

from app.modules.enrichment.adapters.persistence.models import TypeSourceModel
from app.modules.enrichment.domain.type_source import TypeSource
from app.platform.orm_mixins import owned_by
from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()


def _to_domain(model: TypeSourceModel) -> TypeSource:
    return TypeSource(
        id=model.id,
        owner_id=model.owner_id,
        type_id=model.type_id,
        provider=model.provider,
        kind=model.kind,
        mapping=dict(model.mapping),
        position=model.position,
        field_rank=dict(model.field_rank),
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _to_model(source: TypeSource) -> TypeSourceModel:
    return TypeSourceModel(
        id=source.id,
        owner_id=source.owner_id,
        type_id=source.type_id,
        provider=source.provider,
        kind=source.kind,
        mapping=dict(source.mapping),
        position=source.position,
        field_rank=dict(source.field_rank),
        created_at=source.created_at,
        updated_at=source.updated_at,
    )


class SqlAlchemyTypeSourceRepository:
    """Postgres-backed `TypeSourceRepository`, scoped to one session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def replace_for_type(
        self, type_id: uuid.UUID, sources: list[TypeSource], *, owner_id: uuid.UUID
    ) -> None:
        """Make `sources` the whole list for `owner_id`'s type."""
        logger.debug("replacing type sources", type_id=type_id, count=len(sources))
        if len({source.provider for source in sources}) != len(sources):
            raise ValidationError("a type has one source for each provider")
        await self._session.execute(
            delete(TypeSourceModel).where(
                TypeSourceModel.type_id == type_id, TypeSourceModel.owner_id == owner_id
            )
        )
        self._session.add_all(_to_model(source) for source in sources)
        await self._session.flush()

    async def list_for_type(
        self, type_id: uuid.UUID, *, scope: ContentFilter
    ) -> list[TypeSource]:
        """Return a type's sources in the order the type lists them."""
        statement = (
            select(TypeSourceModel)
            .where(
                TypeSourceModel.type_id == type_id,
                owned_by(TypeSourceModel, scope.user_id),
            )
            .order_by(TypeSourceModel.position, TypeSourceModel.provider)
        )
        return [
            _to_domain(m) for m in (await self._session.execute(statement)).scalars()
        ]

    async def list_for_types(
        self, type_ids: list[uuid.UUID], *, scope: ContentFilter
    ) -> dict[uuid.UUID, list[TypeSource]]:
        """Return the sources of each type asked about."""
        statement = (
            select(TypeSourceModel)
            .where(
                TypeSourceModel.type_id.in_(type_ids),
                owned_by(TypeSourceModel, scope.user_id),
            )
            .order_by(TypeSourceModel.position, TypeSourceModel.provider)
        )
        found: dict[uuid.UUID, list[TypeSource]] = {}
        for model in (await self._session.execute(statement)).scalars():
            found.setdefault(model.type_id, []).append(_to_domain(model))
        return found

    async def list_all(self, *, scope: ContentFilter) -> list[TypeSource]:
        """Return every source of every type in `scope`, in listed order."""
        statement = (
            select(TypeSourceModel)
            .where(owned_by(TypeSourceModel, scope.user_id))
            .order_by(TypeSourceModel.position, TypeSourceModel.provider)
        )
        return [
            _to_domain(m) for m in (await self._session.execute(statement)).scalars()
        ]

    async def remove_for_type(
        self, type_id: uuid.UUID, *, scope: ContentFilter
    ) -> None:
        """Delete every source of a type."""
        await self._session.execute(
            delete(TypeSourceModel).where(
                TypeSourceModel.type_id == type_id,
                owned_by(TypeSourceModel, scope.user_id),
            )
        )
