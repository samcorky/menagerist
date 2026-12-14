"""Postgres-backed `AreaRepository`."""

from typing import TYPE_CHECKING

from sqlalchemy import delete, select, update

from app.modules.graph.adapters.persistence.models import AreaModel
from app.modules.graph.domain.area import Area
from app.platform.orm_mixins import owned_by

if TYPE_CHECKING:
    import builtins
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.shared_kernel.content_filter import ContentFilter


def _to_domain(model: AreaModel) -> Area:
    return Area(
        id=model.id,
        owner_id=model.owner_id,
        name=model.name,
        outline=tuple(
            tuple(
                tuple((float(lon), float(lat)) for lon, lat in ring) for ring in polygon
            )
            for polygon in model.outline
        ),
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


class SqlAlchemyAreaRepository:
    """Postgres-backed `AreaRepository`, scoped to a single session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, area: Area) -> None:
        """Keep a new area."""
        self._session.add(
            AreaModel(
                id=area.id,
                owner_id=area.owner_id,
                name=area.name,
                outline=[
                    [[list(corner) for corner in ring] for ring in polygon]
                    for polygon in area.outline
                ],
                created_at=area.created_at,
                updated_at=area.updated_at,
            )
        )
        await self._session.flush()

    async def get(self, area_id: uuid.UUID, *, scope: ContentFilter) -> Area | None:
        """Return the area, or None if there is none in `scope`."""
        model = await self._session.scalar(
            select(AreaModel).where(
                AreaModel.id == area_id, owned_by(AreaModel, scope.user_id)
            )
        )
        return None if model is None else _to_domain(model)

    async def list(self, *, scope: ContentFilter) -> builtins.list[Area]:
        """Return every area in `scope`, by name and then id."""
        models = await self._session.scalars(
            select(AreaModel)
            .where(owned_by(AreaModel, scope.user_id))
            .order_by(AreaModel.name.collate("C"), AreaModel.id)
        )
        return [_to_domain(model) for model in models]

    async def save(self, area: Area) -> None:
        """Keep the changes to an area already held. Only its name can change."""
        await self._session.execute(
            update(AreaModel)
            .where(AreaModel.id == area.id)
            .values(name=area.name, updated_at=area.updated_at)
        )

    async def delete(self, area_id: uuid.UUID) -> None:
        """Forget the area."""
        await self._session.execute(delete(AreaModel).where(AreaModel.id == area_id))
