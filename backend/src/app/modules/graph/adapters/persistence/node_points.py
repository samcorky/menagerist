"""Keeping `node_points` and `edge_points` in step with what they are derived from."""

from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, func, insert, select

from app.modules.graph.adapters.persistence.models import (
    EdgeModel,
    EdgePointModel,
    NodeModel,
    NodePointModel,
)
from app.modules.graph.domain.location import points_of

if TYPE_CHECKING:
    import uuid
    from collections.abc import Mapping

    from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

_BATCH = 500
# Each table of points: its model, its key column's name and what it is derived from.
_NODES = (NodePointModel, "node_id", NodeModel)
_EDGES = (EdgePointModel, "edge_id", EdgeModel)


def _rows(
    key: str,
    row_id: uuid.UUID,
    owner_id: uuid.UUID | None,
    attributes: Mapping[str, Any],
) -> list[dict[str, Any]]:
    return [
        {
            key: row_id,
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
    if rows := _rows("node_id", node_id, owner_id, attributes):
        await session.execute(insert(NodePointModel), rows)


async def write_edge_points(
    session: AsyncSession,
    edge_id: uuid.UUID,
    owner_id: uuid.UUID | None,
    attributes: Mapping[str, Any],
) -> None:
    """Replace one connection's points, in the caller's transaction."""
    await session.execute(
        delete(EdgePointModel).where(EdgePointModel.edge_id == edge_id)
    )
    if rows := _rows("edge_id", edge_id, owner_id, attributes):
        await session.execute(insert(EdgePointModel), rows)


async def rebuild_points(
    connection: AsyncConnection, owner_id: uuid.UUID | None = None
) -> None:
    """Make the points again from their rows, one owner's or everyone's.

    For writes that go to the tables directly, such as a restore.
    """
    for points, key, source in (_NODES, _EDGES):
        # A restore may run on a database still at a revision from before the table.
        table = points.__tablename__
        if await connection.scalar(select(func.to_regclass(table))) is None:
            continue
        rows_from = select(source.id, source.owner_id, source.attributes)
        old = delete(points)
        if owner_id is not None:
            rows_from = rows_from.where(source.owner_id == owner_id)
            old = old.where(points.owner_id == owner_id)
        await connection.execute(old)
        after: uuid.UUID | None = None
        while True:
            page = rows_from.order_by(source.id).limit(_BATCH)
            if after is not None:
                page = page.where(source.id > after)
            batch = (await connection.execute(page)).all()
            if rows := [row for found in batch for row in _rows(key, *found)]:
                await connection.execute(insert(points), rows)
            if len(batch) < _BATCH:
                break
            after = batch[-1].id
