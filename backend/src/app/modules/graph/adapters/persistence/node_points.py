"""Keeping `node_points` in step with the items it is derived from."""

from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, func, insert, select

from app.modules.graph.adapters.persistence.models import NodeModel, NodePointModel
from app.modules.graph.domain.location import points_of

if TYPE_CHECKING:
    import uuid
    from collections.abc import Mapping

    from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

_BATCH = 500


def _rows(
    node_id: uuid.UUID, owner_id: uuid.UUID | None, attributes: Mapping[str, Any]
) -> list[dict[str, Any]]:
    return [
        {
            "node_id": node_id,
            "owner_id": owner_id,
            "field": point.field,
            "sub_key": point.sub_key,
            "position": point.position,
            "lat": point.lat,
            "lon": point.lon,
        }
        for point in points_of(attributes)
    ]


async def write_points(
    session: AsyncSession,
    node_id: uuid.UUID,
    owner_id: uuid.UUID | None,
    attributes: Mapping[str, Any],
) -> None:
    """Replace one item's points, in the caller's transaction."""
    await session.execute(
        delete(NodePointModel).where(NodePointModel.node_id == node_id)
    )
    if rows := _rows(node_id, owner_id, attributes):
        await session.execute(insert(NodePointModel), rows)


async def rebuild_points(
    connection: AsyncConnection, owner_id: uuid.UUID | None = None
) -> None:
    """Make the points again from the items, one owner's or everyone's.

    For writes that go to the tables directly, such as a restore.
    """
    # A restore may run on a database still at a revision from before the table.
    if await connection.scalar(select(func.to_regclass("node_points"))) is None:
        return
    items = select(NodeModel.id, NodeModel.owner_id, NodeModel.attributes)
    old = delete(NodePointModel)
    if owner_id is not None:
        items = items.where(NodeModel.owner_id == owner_id)
        old = old.where(NodePointModel.owner_id == owner_id)
    await connection.execute(old)
    after: uuid.UUID | None = None
    while True:
        page = items.order_by(NodeModel.id).limit(_BATCH)
        if after is not None:
            page = page.where(NodeModel.id > after)
        batch = (await connection.execute(page)).all()
        rows = [row for item in batch for row in _rows(*item)]
        if rows:
            await connection.execute(insert(NodePointModel), rows)
        if len(batch) < _BATCH:
            return
        after = batch[-1].id
