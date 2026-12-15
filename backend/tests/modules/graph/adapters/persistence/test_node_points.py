"""`node_points` stays in step with the items, however they were written."""

import importlib
import uuid
from datetime import date
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import delete, select, text

from app.modules.graph.adapters.persistence.edge_repository import (
    SqlAlchemyEdgeRepository,
)
from app.modules.graph.adapters.persistence.models import EdgePointModel, NodePointModel
from app.modules.graph.adapters.persistence.node_points import rebuild_points
from app.modules.graph.adapters.persistence.node_repository import (
    SqlAlchemyNodeRepository,
)
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.location import points_of
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import ResolvedQuery, parse_query
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration

OWNER = uuid.UUID(int=401)
OTHER = uuid.UUID(int=402)

ATTRIBUTES: dict[str, Any] = {
    "where": {"lat": 50.5, "lon": -5.25},
    "stops": [{"at": {"lat": 3, "lon": 4}}, "odd", {"at": {"lat": 5, "lon": 6}}],
    "text": "Truro",
    "tags": ["a", "b"],
    "half": {"lat": 1},
    "words": {"lat": "1", "lon": "2"},
    "off": {"lat": 91, "lon": 0},
}
type Row = tuple[uuid.UUID | None, str, str, int, float, float]


async def _stored(session: AsyncSession, node: Node) -> set[Row]:
    rows = await session.execute(
        select(NodePointModel).where(NodePointModel.node_id == node.id)
    )
    return {
        (r.owner_id, r.field, r.sub_key, r.position, r.lat, r.lon)
        for r in rows.scalars()
    }


def _expected(owner_id: uuid.UUID | None, attributes: dict[str, Any]) -> set[Row]:
    return {
        (owner_id, p.field, p.sub_key, p.position, p.lat, p.lon)
        for p in points_of(attributes)
    }


async def _item(session: AsyncSession, owner_id: uuid.UUID | None = OWNER) -> Node:
    node = Node.create(
        owner_id=owner_id or OWNER, name="Gig", type="gig", attributes=ATTRIBUTES
    )
    node.owner_id = owner_id
    await SqlAlchemyNodeRepository(session).add(node)
    return node


async def test_points_follow_an_item_as_it_is_added_saved_and_purged(
    db_session: AsyncSession,
) -> None:
    """Adding writes them, saving replaces them and purging removes them."""
    repository = SqlAlchemyNodeRepository(db_session)
    node = await _item(db_session)
    assert await _stored(db_session, node) == _expected(OWNER, ATTRIBUTES)

    node.attributes = {"where": {"lat": 1, "lon": 2}}
    await repository.save(node)
    assert await _stored(db_session, node) == {(OWNER, "where", "", 0, 1.0, 2.0)}

    node.attributes = {}
    await repository.save(node)
    assert await _stored(db_session, node) == set()

    node.attributes = ATTRIBUTES
    await repository.save(node)
    await repository.purge(node.id)
    assert await _stored(db_session, node) == set()


async def test_claiming_an_unowned_item_claims_its_points(
    db_session: AsyncSession,
) -> None:
    """The points carry their item's owner, so they change hands with it."""
    node = await _item(db_session, None)

    await SqlAlchemyNodeRepository(db_session).claim_orphaned(
        OWNER, legacy_owner_ids=frozenset()
    )

    assert await _stored(db_session, node) == _expected(OWNER, ATTRIBUTES)


async def test_rebuilding_makes_one_owners_points_again(
    db_session: AsyncSession,
) -> None:
    """After a direct write to the items, such as a restore."""
    mine = await _item(db_session)
    theirs = await _item(db_session, OTHER)
    await db_session.execute(delete(NodePointModel))

    await rebuild_points(await db_session.connection(), OWNER)

    assert await _stored(db_session, mine) == _expected(OWNER, ATTRIBUTES)
    assert await _stored(db_session, theirs) == set()
    await rebuild_points(await db_session.connection())
    assert await _stored(db_session, theirs) == _expected(OTHER, ATTRIBUTES)


async def test_the_migration_fills_in_what_the_domain_would(
    db_session: AsyncSession,
) -> None:
    """The one-off SQL and `points_of` agree, awkward values included."""
    migration = importlib.import_module("app.alembic.versions.c8d4f0b2e6a9_node_points")
    node = await _item(db_session)
    await db_session.execute(delete(NodePointModel))

    await db_session.execute(text(migration.BACKFILL))

    assert await _stored(db_session, node) == _expected(OWNER, ATTRIBUTES)


async def test_a_search_through_a_connection_reads_the_linked_items_points(
    db_session: AsyncSession,
) -> None:
    """The shortlist must follow the alias a linked-item condition reads from."""
    repository = SqlAlchemyNodeRepository(db_session)
    here = await _item(db_session)
    poster = Node.create(owner_id=OWNER, name="Poster", type="poster")
    await repository.add(poster)
    await SqlAlchemyEdgeRepository(db_session).add(
        Edge.create(owner_id=OWNER, source_id=poster.id, target_id=here.id, type="from")
    )
    near = {"lat": 50.5, "lon": -5.25, "radius_m": 100}
    field = {"kind": "field", "type": "gig", "key": "where", "op": "near"}
    query = parse_query(
        {
            "v": 1,
            "where": {
                "op": "and",
                "children": [
                    {
                        "kind": "connection",
                        "mode": "exists",
                        "where": {"op": "and", "children": [{**field, "value": near}]},
                    }
                ],
            },
        }
    )
    resolved = ResolvedQuery(
        query=query,
        field_kinds={("gig", "where", None): "location"},
        search_exclusions={},
        today=date(2026, 12, 11),
        stale=frozenset(),
    )

    hits = await repository.search(
        scope=ContentFilter.of(OWNER), resolved=resolved, after=None, limit=10
    )

    # Either end of the connection counts, and only the poster's other end is near.
    assert [hit.node.name for hit in hits] == ["Poster"]


async def _edge_points(session: AsyncSession, edge: Edge) -> set[Row]:
    rows = await session.execute(
        select(EdgePointModel).where(EdgePointModel.edge_id == edge.id)
    )
    return {
        (r.owner_id, r.field, r.sub_key, r.position, r.lat, r.lon)
        for r in rows.scalars()
    }


async def _connection(
    session: AsyncSession, owner_id: uuid.UUID | None = OWNER
) -> Edge:
    source = await _item(session, owner_id)
    target = await _item(session, owner_id)
    edge = Edge.create(
        owner_id=OWNER,
        source_id=source.id,
        target_id=target.id,
        type="seen-at",
        attributes=ATTRIBUTES,
    )
    edge.owner_id = owner_id
    await SqlAlchemyEdgeRepository(session).add(edge)
    return edge


async def test_points_follow_a_connection_as_it_is_added_saved_and_purged(
    db_session: AsyncSession,
) -> None:
    """A connection's points are kept as an item's are."""
    repository = SqlAlchemyEdgeRepository(db_session)
    edge = await _connection(db_session)
    assert await _edge_points(db_session, edge) == _expected(OWNER, ATTRIBUTES)

    edge.attributes = {"where": {"lat": 1, "lon": 2}}
    await repository.save(edge)
    assert await _edge_points(db_session, edge) == {(OWNER, "where", "", 0, 1.0, 2.0)}

    await repository.purge(edge.id)
    assert await _edge_points(db_session, edge) == set()


async def test_claiming_and_rebuilding_reach_a_connections_points(
    db_session: AsyncSession,
) -> None:
    """They change hands with the connection, and a restore makes them again."""
    edge = await _connection(db_session, None)
    await SqlAlchemyEdgeRepository(db_session).claim_orphaned(
        OWNER, legacy_owner_ids=frozenset()
    )
    assert await _edge_points(db_session, edge) == _expected(OWNER, ATTRIBUTES)
    await db_session.execute(delete(EdgePointModel))

    await rebuild_points(await db_session.connection(), OWNER)

    assert await _edge_points(db_session, edge) == _expected(OWNER, ATTRIBUTES)


async def test_the_connection_migration_fills_in_what_the_domain_would(
    db_session: AsyncSession,
) -> None:
    """The one-off SQL for connections agrees with `points_of` too."""
    migration = importlib.import_module("app.alembic.versions.d9e5a1c3f7b2_edge_points")
    edge = await _connection(db_session)
    await db_session.execute(delete(EdgePointModel))

    await db_session.execute(text(migration.BACKFILL))

    assert await _edge_points(db_session, edge) == _expected(OWNER, ATTRIBUTES)
