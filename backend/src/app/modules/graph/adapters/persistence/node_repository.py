from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import (
    Text,
    and_,
    any_,
    case,
    cast,
    column,
    delete,
    func,
    literal,
    not_,
    or_,
    select,
    true,
    union_all,
    update,
)
from sqlalchemy.dialects.postgresql import (
    ARRAY,
    JSONB,
    UUID,
    aggregate_order_by,
    insert,
)
from sqlalchemy.orm import Mapped, aliased

from app.modules.graph.adapters.persistence.aggregate_sql import (
    CONNECTIONS,
    ITEMS,
    PAIR_EDGE,
    connection_pairs,
    connection_statement as aggregate_connection_statement,
    group_values as group_values_of,
    outside as aggregate_outside,
    read as read_aggregate,
    read_groups as read_aggregate_groups,
    statement as aggregate_statement,
)
from app.modules.graph.adapters.persistence.models import (
    EdgeModel,
    NodeFavouriteModel,
    NodeModel,
    NodePointModel,
)
from app.modules.graph.adapters.persistence.node_points import write_points
from app.modules.graph.adapters.persistence.query_env import QueryEnv
from app.modules.graph.adapters.persistence.query_sql import (
    after_clause,
    compile_where,
    favourite_clause,
    order_by,
    related_filters,
    sort_expressions,
)
from app.modules.graph.adapters.persistence.reach_sql import execute_walk, walk
from app.modules.graph.adapters.persistence.related_sql import related_sql
from app.modules.graph.adapters.persistence.search_sql import (
    has_matching_row,
    like_pattern,
    prepare_for_text,
    search_clause,
    unaccent_ilike,
)
from app.modules.graph.adapters.persistence.type_slugs import slugs as _slugs
from app.modules.graph.application.field_kinds import KIND_OPERATORS
from app.modules.graph.application.schema_meta import NAMESPACE
from app.modules.graph.domain import reach as reach_rules
from app.modules.graph.domain.aggregate import GroupValue
from app.modules.graph.domain.location import SPOT_ITEMS, Box, PointGroup, longitude
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import (
    ConnectionCondition,
    ItemFieldUse,
    SearchHit,
    TextCondition,
    TypeCount,
    walk_conditions,
)
from app.modules.graph.domain.reach import Reached
from app.platform.keyset import SortColumn, keyset_page, text_column, timestamp_column
from app.platform.orm_mixins import claim_rows, owned_by
from app.platform.text_search import contains_any
from app.shared_kernel.paging import Page, parse_text

if TYPE_CHECKING:
    import builtins
    import collections.abc
    import uuid
    from collections.abc import Collection, Mapping, Sequence

    from sqlalchemy import ColumnElement, CompoundSelect, Result, Select
    from sqlalchemy.ext.asyncio import AsyncSession
    from sqlalchemy.orm import InstrumentedAttribute
    from sqlalchemy.sql import Executable

    from app.modules.graph.domain.aggregate import (
        MeasureValue,
        ResolvedGroup,
        ResolvedMeasure,
    )
    from app.modules.graph.domain.expression import Related
    from app.modules.graph.domain.expression_functions import Value
    from app.modules.graph.domain.location import PointField
    from app.modules.graph.domain.query import Cursor, RelationshipInfo, ResolvedQuery
    from app.modules.graph.domain.reach import ReachDirection
    from app.modules.graph.ports.external_conditions import ExternalConditions
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import PageRequest

logger = structlog.get_logger()

# What `page` can sort by; the names are fields of the API's item response. The name
# folds case and accents like the search sort, so a list and a search agree.
_SORT_COLUMNS = {
    "name": SortColumn(
        expr=func.lower(func.immutable_unaccent(NodeModel.name)).collate("C"),
        parse=parse_text,
    ),
    "type": text_column(NodeModel.type),
    "created_at": timestamp_column(NodeModel.created_at),
    "updated_at": timestamp_column(NodeModel.updated_at),
    "edited_at": timestamp_column(NodeModel.edited_at),
}

# What `list_deleted` can sort by; the names are fields of the deleted item response.
_DELETED_SORT_COLUMNS = {
    "deleted_at": timestamp_column(NodeModel.deleted_at),
    "name": text_column(NodeModel.name),
}


def _to_domain(model: NodeModel) -> Node:
    """Convert an ORM row into the domain entity."""
    return Node(
        id=model.id,
        owner_id=model.owner_id,
        name=model.name,
        type=model.type,
        description=model.description,
        attributes=model.attributes,
        tags=model.tags,
        extra_schema=model.extra_schema,
        edited_at=model.edited_at,
        created_at=model.created_at,
        updated_at=model.updated_at,
        deleted_at=model.deleted_at,
    )


def _to_model(node: Node) -> NodeModel:
    """Convert a domain entity into its ORM row."""
    return NodeModel(
        id=node.id,
        owner_id=node.owner_id,
        name=node.name,
        type=node.type,
        description=node.description,
        attributes=node.attributes,
        tags=node.tags,
        extra_schema=node.extra_schema,
        edited_at=node.edited_at,
        created_at=node.created_at,
        updated_at=node.updated_at,
        deleted_at=node.deleted_at,
    )


def _in_scope(scope: ContentFilter) -> ColumnElement[bool]:
    """The one visibility predicate: live rows the `scope` covers.

    Rows with no owner are visible only under `everyone()`.
    """
    return and_(NodeModel.deleted_at.is_(None), owned_by(NodeModel, scope.user_id))


def _of_field(field: PointField | None) -> tuple[ColumnElement[bool], ...]:
    """Narrow points to one field's, if one is named."""
    if field is None:
        return ()
    return (
        NodePointModel.field == field.key,
        NodePointModel.sub_key == field.sub_key,
    )


def _ends(
    node_ids: collections.abc.Collection[uuid.UUID] | None,
    scope: ContentFilter,
    relationships: collections.abc.Collection[str] | None,
) -> CompoundSelect[tuple[uuid.UUID, uuid.UUID]]:
    """Each live edge at the items, once from each end that is one of them.

    `None` is every item. Two selects, not one with an `or`, so each can use its own
    index.
    """

    def wanted(end: InstrumentedAttribute[uuid.UUID]) -> ColumnElement[bool]:
        if node_ids is None:
            return true()
        return end == any_(cast(list(node_ids), ARRAY(UUID)))

    live = and_(EdgeModel.deleted_at.is_(None), owned_by(EdgeModel, scope.user_id))
    if relationships is not None:
        live = and_(live, EdgeModel.type.in_(relationships))
    source, target = EdgeModel.source_id, EdgeModel.target_id
    return union_all(
        select(source.label("near"), target.label("far")).where(live, wanted(source)),
        select(target.label("near"), source.label("far")).where(live, wanted(target)),
    )


def _id_in(ids: collections.abc.Collection[uuid.UUID]) -> ColumnElement[bool]:
    """Match any of `ids` with one array parameter.

    `IN` binds one parameter per id: slow to build at thousands of ids, and
    asyncpg refuses more than 32767.
    """
    return NodeModel.id == any_(cast(list(ids), ARRAY(UUID)))


def _has_text(resolved: ResolvedQuery) -> bool:
    """Whether the query matches or ranks by text, which is what needs the settings."""
    return any(
        isinstance(c, TextCondition) for _, c in walk_conditions(resolved.query.where)
    ) or any(key.by == "relevance" for key in resolved.query.sort)


def _has_deep_connection(resolved: ResolvedQuery) -> bool:
    return any(
        isinstance(c, ConnectionCondition) and c.depth > 1
        for _, c in walk_conditions(resolved.query.where)
    )


async def _jit_off_for_text(session: AsyncSession, *, has_text: bool) -> None:
    """Prepare the transaction for a text search, if it is one."""
    if has_text:
        await prepare_for_text(session)


class SqlAlchemyNodeRepository:
    """Postgres-backed `NodeRepository`, scoped to a single session/transaction."""

    def __init__(
        self, session: AsyncSession, external: ExternalConditions | None = None
    ) -> None:
        self._session = session
        self._external = external

    async def _run(
        self, stmt: Executable, resolved: ResolvedQuery | None
    ) -> Result[Any]:
        """Execute a query, under the walk time limit when it follows several hops."""
        if resolved is not None and _has_deep_connection(resolved):
            return await execute_walk(self._session, stmt)
        return await self._session.execute(stmt)

    async def _viewed(
        self, nodes: builtins.list[Node], scope: ContentFilter
    ) -> builtins.list[Node]:
        """Mark each node with whether the scope's person has favourited it."""
        if scope.user_id is None or not nodes:
            return nodes
        found = await self._session.execute(
            select(NodeFavouriteModel.node_id).where(
                NodeFavouriteModel.user_id == scope.user_id,
                NodeFavouriteModel.node_id
                == any_(cast([node.id for node in nodes], ARRAY(UUID))),
            )
        )
        favourited = set(found.scalars())
        for node in nodes:
            node.favourite = node.id in favourited
        return nodes

    async def set_favourite(
        self, node_id: uuid.UUID, favourite: bool, *, scope: ContentFilter
    ) -> None:
        """Favourite or unfavourite a live node for the scope's person."""
        if scope.user_id is None:
            msg = "A favourite belongs to one person; the scope names none."
            raise ValueError(msg)
        visible = await self._session.execute(
            select(NodeModel.id).where(_in_scope(scope), NodeModel.id == node_id)
        )
        if visible.scalar_one_or_none() is None:
            return
        if favourite:
            await self._session.execute(
                insert(NodeFavouriteModel)
                .values(
                    user_id=scope.user_id, node_id=node_id, created_at=datetime.now(UTC)
                )
                .on_conflict_do_nothing()
            )
        else:
            await self._session.execute(
                delete(NodeFavouriteModel).where(
                    NodeFavouriteModel.user_id == scope.user_id,
                    NodeFavouriteModel.node_id == node_id,
                )
            )
        await self._session.flush()

    async def add(self, node: Node) -> None:
        """Add a new node.

        Flushes immediately so the row is visible to later reads/writes within
        the same unit of work - e.g. an edge referencing this node's id,
        inserted later in the same transaction.
        """
        logger.debug("adding node", node_id=node.id)
        self._session.add(_to_model(node))
        await self._session.flush()
        await write_points(self._session, node.id, node.owner_id, node.attributes)
        if node.favourite and node.owner_id is not None:
            self._session.add(
                NodeFavouriteModel(
                    user_id=node.owner_id, node_id=node.id, created_at=datetime.now(UTC)
                )
            )
            await self._session.flush()

    async def save(self, node: Node) -> None:
        """Persist changes to an existing node."""
        logger.debug("saving node", node_id=node.id)
        await self._session.merge(_to_model(node))
        await self._session.flush()
        await write_points(self._session, node.id, node.owner_id, node.attributes)

    async def mark_edited(
        self, node_id: uuid.UUID, at: datetime, *, scope: ContentFilter
    ) -> None:
        """Note when the owner last worked on an item."""
        await self._session.execute(
            update(NodeModel)
            .where(owned_by(NodeModel, scope.user_id), NodeModel.id == node_id)
            .values(edited_at=at)
        )

    async def get(self, node_id: uuid.UUID, *, scope: ContentFilter) -> Node | None:
        """Return the node with `node_id`, or `None` if missing, deleted or unseen."""
        logger.debug("fetching node", node_id=node_id)
        result = await self._session.execute(
            select(NodeModel).where(_in_scope(scope), NodeModel.id == node_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None
        return (await self._viewed([_to_domain(model)], scope))[0]

    @staticmethod
    def _filtered(
        scope: ContentFilter,
        *,
        type: str | collections.abc.Collection[str] | None,
        q: str | None,
        favourite: bool | None,
        ids: collections.abc.Collection[uuid.UUID] | None,
        attribute_search_exclusions: Mapping[str, Sequence[str]] | None,
    ) -> Select[NodeModel]:
        """The live nodes in `scope` that the list filters keep."""
        stmt = select(NodeModel).where(_in_scope(scope))
        if ids is not None:
            stmt = stmt.where(_id_in(ids))
        if type is not None:
            stmt = stmt.where(NodeModel.type.in_(_slugs(type)))
        if q is not None:
            stmt = stmt.where(search_clause(q, attribute_search_exclusions))
        if favourite is not None:
            stmt = stmt.where(favourite_clause(scope.user_id, favourite))
        return stmt

    async def list(
        self,
        *,
        scope: ContentFilter,
        after: uuid.UUID | None,
        limit: int,
        type: str | collections.abc.Collection[str] | None = None,
        q: str | None = None,
        favourite: bool | None = None,
        ids: collections.abc.Collection[uuid.UUID] | None = None,
        attribute_search_exclusions: Mapping[str, Sequence[str]] | None = None,
    ) -> list[Node]:
        """List non-deleted node ordered by id, starting after `after` if given."""
        logger.debug("listing nodes", after=after, limit=limit, type=type)
        if ids is not None and not ids:
            return []
        stmt = self._filtered(
            scope,
            type=type,
            q=q,
            favourite=favourite,
            ids=ids,
            attribute_search_exclusions=attribute_search_exclusions,
        )
        stmt = stmt.order_by(NodeModel.id).limit(limit)
        if after is not None:
            stmt = stmt.where(NodeModel.id > after)
        await _jit_off_for_text(self._session, has_text=q is not None)
        result = await self._session.execute(stmt)
        return await self._viewed([_to_domain(m) for m in result.scalars()], scope)

    async def page(
        self,
        *,
        scope: ContentFilter,
        page: PageRequest,
        type: str | collections.abc.Collection[str] | None = None,
        q: str | None = None,
        favourite: bool | None = None,
        ids: collections.abc.Collection[uuid.UUID] | None = None,
        attribute_search_exclusions: Mapping[str, Sequence[str]] | None = None,
    ) -> Page[Node]:
        """One page of non-deleted nodes, in the order `page` asks."""
        logger.debug("paging nodes", page=page, type=type)
        if ids is not None and not ids:
            return Page(items=[])
        stmt = self._filtered(
            scope,
            type=type,
            q=q,
            favourite=favourite,
            ids=ids,
            attribute_search_exclusions=attribute_search_exclusions,
        )
        await _jit_off_for_text(self._session, has_text=q is not None)
        found = await keyset_page(
            self._session,
            stmt,
            id_column=NodeModel.id,
            columns=_SORT_COLUMNS,
            request=page,
            to_domain=_to_domain,
        )
        return Page(items=await self._viewed(found.items, scope), next=found.next)

    async def search(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        after: Cursor | None,
        limit: int,
        exclude_ids: collections.abc.Collection[uuid.UUID] | None = None,
    ) -> builtins.list[SearchHit]:
        """Return one page of live nodes matching the query, in its order.

        The scope is its own WHERE term, so an `or` in the query cannot widen it.
        Nodes in `exclude_ids` are left out before the page is cut.
        """
        logger.debug("searching nodes", after=after, limit=limit)
        exprs = sort_expressions(resolved)
        stmt = select(NodeModel, *exprs).where(_in_scope(scope))
        if exclude_ids:
            stmt = stmt.where(not_(_id_in(exclude_ids)))
        where = compile_where(resolved, QueryEnv(scope=scope, external=self._external))
        if where is not None:
            stmt = stmt.where(where)
        if after is not None:
            stmt = stmt.where(after_clause(resolved, exprs, after))
        stmt = stmt.order_by(*order_by(resolved, exprs)).limit(limit)
        await _jit_off_for_text(self._session, has_text=_has_text(resolved))
        rows = (await self._run(stmt, resolved)).all()
        nodes = await self._viewed([_to_domain(row[0]) for row in rows], scope)
        return [
            SearchHit(node=node, sort_values=tuple(row[1:]))
            for node, row in zip(nodes, rows, strict=True)
        ]

    async def search_count(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        limit: int | None = None,
        ids: collections.abc.Collection[uuid.UUID] | None = None,
        exclude_ids: collections.abc.Collection[uuid.UUID] | None = None,
    ) -> int:
        """Return how many live nodes in `scope` match the query.

        With `limit`, counting stops at that many matches. With `ids`, only those
        nodes count; nodes in `exclude_ids` never do.
        """
        logger.debug("counting search results", limit=limit)
        matches = select(NodeModel.id).where(_in_scope(scope))
        if ids is not None:
            matches = matches.where(_id_in(ids))
        if exclude_ids:
            matches = matches.where(not_(_id_in(exclude_ids)))
        where = compile_where(resolved, QueryEnv(scope=scope, external=self._external))
        if where is not None:
            matches = matches.where(where)
        if limit is not None:
            matches = matches.limit(limit)
        stmt = select(func.count()).select_from(matches.subquery())
        await _jit_off_for_text(self._session, has_text=_has_text(resolved))
        return int((await self._run(stmt, resolved)).scalar_one())

    async def neighbours(
        self,
        of: collections.abc.Collection[uuid.UUID],
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        exclude_ids: collections.abc.Collection[uuid.UUID],
        limit: int,
        relationships: collections.abc.Collection[str] | None = None,
    ) -> builtins.list[uuid.UUID]:
        """Ids of live items one connection from any of `of`, in id order."""
        logger.debug("finding neighbours", of=len(of), limit=limit)
        ends = _ends(of, scope, relationships).subquery()
        stmt = select(NodeModel.id).where(
            _in_scope(scope), NodeModel.id.in_(select(ends.c.far))
        )
        if exclude_ids:
            stmt = stmt.where(not_(_id_in(exclude_ids)))
        where = compile_where(resolved, QueryEnv(scope=scope, external=self._external))
        if where is not None:
            stmt = stmt.where(where)
        await _jit_off_for_text(self._session, has_text=_has_text(resolved))
        stmt = stmt.order_by(NodeModel.id).limit(limit)
        return list((await self._run(stmt, resolved)).scalars())

    async def connection_counts(
        self,
        node_ids: collections.abc.Collection[uuid.UUID],
        *,
        scope: ContentFilter,
    ) -> dict[uuid.UUID, int]:
        """How many live connections to live items each item has."""
        ends = _ends(node_ids, scope, None).subquery()
        stmt = (
            select(ends.c.near, func.count())
            .join(NodeModel, NodeModel.id == ends.c.far)
            .where(_in_scope(scope))
            .group_by(ends.c.near)
        )
        rows = (await self._session.execute(stmt)).tuples()
        return dict(rows.all())

    async def most_connected(
        self,
        *,
        scope: ContentFilter,
        limit: int,
        relationships: collections.abc.Collection[str] | None = None,
    ) -> builtins.list[uuid.UUID]:
        """Ids of live items, the most connected first (ties by id), up to `limit`."""
        ends = _ends(None, scope, relationships).subquery()
        far = aliased(NodeModel)
        counts = (
            select(ends.c.near, func.count().label("found"))
            .join(far, far.id == ends.c.far)
            .where(far.deleted_at.is_(None), owned_by(far, scope.user_id))
            .group_by(ends.c.near)
            .subquery()
        )
        stmt = (
            select(NodeModel.id)
            .outerjoin(counts, counts.c.near == NodeModel.id)
            .where(_in_scope(scope))
            .order_by(func.coalesce(counts.c.found, 0).desc(), NodeModel.id)
            .limit(limit)
        )
        return list((await self._session.execute(stmt)).scalars())

    async def map_points(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        area: Box,
        cell: float,
        field: PointField | None = None,
    ) -> builtins.list[PointGroup]:
        """Return the places of matching items inside `area`, grouped by square."""
        logger.debug("grouping places", cell=cell)
        east = case(
            (NodePointModel.lon < area.west, NodePointModel.lon - area.west + 360),
            else_=NodePointModel.lon - area.west,
        )
        inside_lon = (
            and_(NodePointModel.lon >= area.west, NodePointModel.lon <= area.east)
            if area.west <= area.east
            else or_(NodePointModel.lon >= area.west, NodePointModel.lon <= area.east)
        )
        points = (
            select(
                NodePointModel.node_id.label("node_id"),
                NodePointModel.lat.label("lat"),
                east.label("east"),
            )
            .join(NodeModel, NodeModel.id == NodePointModel.node_id)
            .where(
                _in_scope(scope),
                NodePointModel.lat.between(area.south, area.north),
                inside_lon,
                *_of_field(field),
            )
        )
        where = compile_where(resolved, QueryEnv(scope=scope, external=self._external))
        if where is not None:
            points = points.where(where)
        found = points.subquery()
        row = func.floor((found.c.lat - area.south) / cell)
        column = func.floor(found.c.east / cell)
        ids = func.array_agg(aggregate_order_by(found.c.node_id, found.c.node_id))
        stmt = (
            select(
                func.count().label("places"),
                func.avg(found.c.lat).label("lat"),
                func.avg(found.c.east).label("east"),
                func.min(found.c.lat).label("south"),
                func.max(found.c.lat).label("north"),
                func.min(found.c.east).label("west"),
                func.max(found.c.east).label("far_east"),
                ids[1:SPOT_ITEMS].label("ids"),
            )
            .group_by(row, column)
            .order_by(row, column)
        )
        await _jit_off_for_text(self._session, has_text=_has_text(resolved))
        return [
            PointGroup(
                count=g.places,
                lat=g.lat,
                lon=longitude(area.west + g.east),
                area=Box(
                    south=g.south,
                    west=longitude(area.west + g.west),
                    north=g.north,
                    east=longitude(area.west + g.far_east),
                ),
                node_ids=tuple(dict.fromkeys(g.ids))
                if g.south == g.north and g.west == g.far_east
                else (),
            )
            for g in await self._run(stmt, resolved)
        ]

    async def count_unplaced(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        field: PointField | None = None,
        limit: int,
    ) -> int:
        """Return how many matching items have no place, up to `limit`."""
        placed = select(NodePointModel.node_id).where(
            NodePointModel.node_id == NodeModel.id, *_of_field(field)
        )
        matches = select(NodeModel.id).where(_in_scope(scope), ~placed.exists())
        where = compile_where(resolved, QueryEnv(scope=scope, external=self._external))
        if where is not None:
            matches = matches.where(where)
        stmt = select(func.count()).select_from(matches.limit(limit).subquery())
        await _jit_off_for_text(self._session, has_text=_has_text(resolved))
        return int((await self._run(stmt, resolved)).scalar_one())

    async def count(
        self,
        *,
        scope: ContentFilter,
        type: str | collections.abc.Collection[str] | None = None,
        q: str | None = None,
        favourite: bool | None = None,
        ids: collections.abc.Collection[uuid.UUID] | None = None,
        attribute_search_exclusions: Mapping[str, Sequence[str]] | None = None,
        limit: int | None = None,
    ) -> int:
        """Return the number of non-deleted nodes matching the filters.

        With `limit`, counting stops at that many matches.
        """
        logger.debug("counting nodes", type=type, limit=limit)
        if ids is not None and not ids:
            return 0
        matches = select(NodeModel.id).where(_in_scope(scope))
        if ids is not None:
            matches = matches.where(_id_in(ids))
        if type is not None:
            matches = matches.where(NodeModel.type.in_(_slugs(type)))
        if q is not None:
            matches = matches.where(search_clause(q, attribute_search_exclusions))
        if favourite is not None:
            matches = matches.where(favourite_clause(scope.user_id, favourite))
        if limit is not None:
            matches = matches.limit(limit)
        stmt = select(func.count()).select_from(matches.subquery())
        await _jit_off_for_text(self._session, has_text=q is not None)
        result = await self._session.execute(stmt)
        return result.scalar_one()

    async def random(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery | None = None,
        type: str | collections.abc.Collection[str] | None = None,
        favourite: bool | None = None,
        ids: collections.abc.Collection[uuid.UUID] | None = None,
    ) -> Node | None:
        """Return one matching live node at random, or `None`.

        Sorts the matches by `random()` and keeps one, which reads every match:
        fine for a personal collection, and it keeps the choice uniform.
        """
        logger.debug("picking a random node", type=type)
        if ids is not None and not ids:
            return None
        stmt = select(NodeModel).where(_in_scope(scope))
        if ids is not None:
            stmt = stmt.where(_id_in(ids))
        if type is not None:
            stmt = stmt.where(NodeModel.type.in_(_slugs(type)))
        if favourite is not None:
            stmt = stmt.where(favourite_clause(scope.user_id, favourite))
        if resolved is not None:
            where = compile_where(
                resolved, QueryEnv(scope=scope, external=self._external)
            )
            if where is not None:
                stmt = stmt.where(where)
        await _jit_off_for_text(
            self._session, has_text=resolved is not None and _has_text(resolved)
        )
        model = (
            await self._run(stmt.order_by(func.random()).limit(1), resolved)
        ).scalar_one_or_none()
        if model is None:
            return None
        return (await self._viewed([_to_domain(model)], scope))[0]

    async def reach(
        self,
        start_id: uuid.UUID,
        *,
        relationship: str,
        direction: ReachDirection,
        max_depth: int,
        scope: ContentFilter,
    ) -> builtins.list[Reached]:
        """Items reachable from `start_id` by `relationship`, as a recursive walk.

        A recursive CTE cannot see the items it has already visited, so loops
        are bounded by `max_depth` and the outer query keeps each item's
        shallowest depth.
        """
        logger.debug("reaching items", start_id=start_id, relationship=relationship)
        steps = walk(
            start_id,
            relationship=relationship,
            direction=direction,
            max_depth=max_depth,
            scope=scope,
        )
        shallowest = func.min(steps.c.depth).label("depth")
        rows = await execute_walk(
            self._session,
            select(steps.c.node_id, shallowest)
            .where(steps.c.node_id != start_id)
            .group_by(steps.c.node_id)
            .order_by(shallowest, steps.c.node_id)
            .limit(reach_rules.MAX_REACHED + 1),
        )
        found = [Reached(node_id=row.node_id, depth=row.depth) for row in rows]
        if len(found) > reach_rules.MAX_REACHED:
            raise reach_rules.ReachTooLargeError
        return found

    async def aggregate(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        measures: Sequence[ResolvedMeasure],
    ) -> builtins.list[MeasureValue]:
        """Evaluate each measure over the live nodes in `scope` that match."""
        logger.debug("aggregating nodes", measures=len(measures))
        where = compile_where(resolved, QueryEnv(scope=scope, external=self._external))
        await _jit_off_for_text(self._session, has_text=_has_text(resolved))
        answers: builtins.list[MeasureValue] = []
        for measure in measures:
            stmt = aggregate_statement(
                measure, scope=scope, today=resolved.today
            ).where(_in_scope(scope))
            if where is not None:
                stmt = stmt.where(where)
            rows = (await self._run(stmt, resolved)).all()
            answers.append(read_aggregate(measure, rows))
        return answers

    async def related_values(
        self,
        nodes: collections.abc.Sequence[Node],
        steps: collections.abc.Collection[Related],
        *,
        scope: ContentFilter,
        relationships: collections.abc.Mapping[str, RelationshipInfo],
        wheres: collections.abc.Mapping[Related, ResolvedQuery] | None = None,
    ) -> builtins.dict[uuid.UUID, builtins.dict[Related, Value | None]]:
        """What each related step gives for each of `nodes`, counted in one query."""
        ordered = list(steps)
        if not ordered or not nodes:
            return {}
        count = related_sql(relationships, scope, related_filters(wheres or {}, scope))
        rows = (
            await self._session.execute(
                select(NodeModel.id, *(count(step) for step in ordered)).where(
                    NodeModel.id.in_([node.id for node in nodes])
                )
            )
        ).all()
        found: builtins.dict[uuid.UUID, builtins.dict[Related, Value | None]] = {}
        for row in rows:
            figures: builtins.list[Value | None] = list(row[1:])
            found[row[0]] = dict(zip(ordered, figures, strict=True))
        return found

    async def aggregate_connections(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        measures: Sequence[ResolvedMeasure],
    ) -> builtins.list[MeasureValue]:
        """Evaluate each measure over the live connections touching matching nodes."""
        logger.debug("aggregating connections", measures=len(measures))
        where = compile_where(resolved, QueryEnv(scope=scope, external=self._external))
        await _jit_off_for_text(self._session, has_text=_has_text(resolved))
        visible = select(NodeModel.id).where(_in_scope(scope))
        matched = select(NodeModel.id).where(_in_scope(scope))
        if where is not None:
            matched = matched.where(where)
        answers: builtins.list[MeasureValue] = []
        for measure in measures:
            stmt = aggregate_connection_statement(measure).where(
                EdgeModel.deleted_at.is_(None),
                owned_by(EdgeModel, scope.user_id),
                EdgeModel.source_id.in_(visible),
                EdgeModel.target_id.in_(visible),
                or_(
                    EdgeModel.source_id.in_(matched),
                    EdgeModel.target_id.in_(matched),
                ),
            )
            rows = (await self._run(stmt, resolved)).all()
            answers.append(read_aggregate(measure, rows))
        return answers

    async def aggregate_groups(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        group: ResolvedGroup,
        measures: Sequence[ResolvedMeasure],
    ) -> builtins.list[GroupValue]:
        """Evaluate the measures in each group of the live nodes in `scope`."""
        logger.debug("aggregating nodes by group", measures=len(measures))
        where = compile_where(resolved, QueryEnv(scope=scope, external=self._external))
        await _jit_off_for_text(self._session, has_text=_has_text(resolved))
        answers: builtins.list[dict[str | None, MeasureValue]] = []
        sizes: builtins.list[Any] = []
        visible = select(NodeModel.id).where(_in_scope(scope))
        # Connection types are sized by their connections, anything else by its items.
        first = CONNECTIONS if group.group.by == "connection" else ITEMS
        for measure in (first, *measures):
            if measure.measure.on_connections:
                pairs = connection_pairs(
                    group,
                    scope,
                    [
                        _in_scope(scope),
                        *([] if where is None else [where]),
                        PAIR_EDGE.c.deleted_at.is_(None),
                        true()
                        if scope.user_id is None
                        else PAIR_EDGE.c.owner_id == scope.user_id,
                        PAIR_EDGE.c.source_id.in_(visible),
                        PAIR_EDGE.c.target_id.in_(visible),
                    ],
                )
                rows = (
                    await self._run(
                        aggregate_connection_statement(measure, pairs), resolved
                    )
                ).all()
                if measure is first:
                    sizes = [(row[0], None, row[-1]) for row in rows]
                else:
                    answers.append(read_aggregate_groups(measure, rows))
                continue
            stmt = aggregate_statement(
                measure, group, scope=scope, today=resolved.today
            ).where(_in_scope(scope))
            if where is not None:
                stmt = stmt.where(where)
            rows = (await self._run(stmt, resolved)).all()
            if measure is first:
                sizes = [tuple(row) for row in rows]
            else:
                answers.append(read_aggregate_groups(measure, rows))
        return group_values_of(sizes, answers)

    async def aggregate_outside_groups(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        group: ResolvedGroup,
        measures: Sequence[ResolvedMeasure],
        shown: collections.abc.Collection[str | None],
    ) -> GroupValue:
        """Evaluate the measures over the nodes in a group that is not `shown`."""
        where = compile_where(resolved, QueryEnv(scope=scope, external=self._external))
        await _jit_off_for_text(self._session, has_text=_has_text(resolved))
        by_type = group.group.by == "connection"
        # Connection types are not item groups: every item is in play, and the
        # connections left out are those of a type that is not shown.
        hidden = (
            select(NodeModel.id) if by_type else aggregate_outside(group, shown, scope)
        ).where(_in_scope(scope))
        elsewhere = (
            EdgeModel.type.notin_([key for key in shown if key is not None])
            if by_type
            else None
        )
        values: builtins.list[MeasureValue] = []
        size = 0
        for measure in (CONNECTIONS if by_type else ITEMS, *measures):
            if measure.measure.on_connections:
                found = await self._outside_connections(
                    measure, scope, resolved, where, hidden, elsewhere
                )
                if measure is CONNECTIONS:
                    size = int(found.value or 0)
                else:
                    values.append(found)
                continue
            stmt = aggregate_statement(
                measure, scope=scope, today=resolved.today
            ).where(_in_scope(scope), NodeModel.id.in_(hidden))
            if where is not None:
                stmt = stmt.where(where)
            rows = (await self._run(stmt, resolved)).all()
            if measure is ITEMS:
                size = int(rows[0][0])
            else:
                values.append(read_aggregate(measure, rows))
        return GroupValue(key=None, count=size, values=tuple(values))

    async def _outside_connections(
        self,
        measure: ResolvedMeasure,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        where: ColumnElement[bool] | None,
        hidden: Select[Any],
        elsewhere: ColumnElement[bool] | None = None,
    ) -> MeasureValue:
        """A measure over the connections touching the matching nodes in `hidden`."""
        visible = select(NodeModel.id).where(_in_scope(scope))
        inside = select(NodeModel.id).where(_in_scope(scope), NodeModel.id.in_(hidden))
        if where is not None:
            inside = inside.where(where)
        stmt = aggregate_connection_statement(measure).where(
            EdgeModel.deleted_at.is_(None),
            owned_by(EdgeModel, scope.user_id),
            EdgeModel.source_id.in_(visible),
            EdgeModel.target_id.in_(visible),
            or_(EdgeModel.source_id.in_(inside), EdgeModel.target_id.in_(inside)),
            *([] if elsewhere is None else [elsewhere]),
        )
        return read_aggregate(measure, (await self._run(stmt, resolved)).all())

    async def count_by_type(
        self,
        *,
        scope: ContentFilter,
        ids: collections.abc.Collection[uuid.UUID] | None = None,
        resolved: ResolvedQuery | None = None,
    ) -> builtins.list[TypeCount]:
        """Count live nodes in `scope` per item type; untyped is one NULL row."""
        logger.debug("counting nodes by type")
        if ids is not None and not ids:
            return []
        total = func.count()
        stmt = select(NodeModel.type, total).where(_in_scope(scope))
        if ids is not None:
            stmt = stmt.where(_id_in(ids))
        if resolved is not None:
            where = compile_where(
                resolved, QueryEnv(scope=scope, external=self._external)
            )
            if where is not None:
                stmt = stmt.where(where)
        stmt = stmt.group_by(NodeModel.type).order_by(
            total.desc(), NodeModel.type.collate("C").asc().nulls_last()
        )
        result = await self._run(stmt, resolved)
        rows: Sequence[Any] = result.all()
        return [TypeCount(type=row[0], count=int(row[1])) for row in rows]

    async def clear_type(self, type_slug: str, *, scope: ContentFilter) -> None:
        """Set `type` to NULL on all non-deleted nodes if type matches `type_slug`."""
        logger.debug("clearing node type", type_slug=type_slug)
        stmt = (
            update(NodeModel)
            .where(_in_scope(scope), NodeModel.type == type_slug)
            .values(type=None)
        )
        await self._session.execute(stmt)
        await self._session.flush()

    async def types_of(
        self, node_ids: Collection[uuid.UUID], *, scope: ContentFilter
    ) -> dict[uuid.UUID, str]:
        """Return the type slug of each of these non-deleted nodes that has one."""
        stmt = select(NodeModel.id, NodeModel.type).where(
            _in_scope(scope),
            NodeModel.id.in_(list(node_ids)),
            NodeModel.type.is_not(None),
        )
        rows = (await self._session.execute(stmt)).all()
        return {node_id: slug for node_id, slug in rows if slug is not None}

    async def ids_with_attribute_value(
        self,
        type_slug: str,
        key: str,
        value: str | int | float,
        *,
        scope: ContentFilter,
        limit: int,
    ) -> builtins.list[uuid.UUID]:
        """Return ids of non-deleted nodes of `type_slug` whose `key` equals `value`."""
        logger.debug("finding nodes by attribute value", type_slug=type_slug, key=key)
        stmt = (
            select(NodeModel.id)
            .where(
                _in_scope(scope),
                NodeModel.type == type_slug,
                NodeModel.attributes.contains({key: value}),
            )
            .order_by(NodeModel.id)
            .limit(limit)
        )
        return list((await self._session.execute(stmt)).scalars())

    async def namesakes(
        self,
        type_slug: str,
        names: Sequence[str],
        *,
        scope: ContentFilter,
    ) -> dict[str, tuple[uuid.UUID, str]]:
        """For each of `names`, one live node of `type_slug` called that."""
        if not names:
            return {}

        # Folded as the index on (owner, folded name) is, so it can serve this.
        def folded(text: ColumnElement[str] | Mapped[str]) -> ColumnElement[str]:
            return func.lower(func.immutable_unaccent(text)).collate("C")

        wanted = select(
            func.unnest(cast(list(dict.fromkeys(names)), ARRAY(Text))).label("name")
        ).subquery("wanted")
        stmt = (
            select(wanted.c.name, NodeModel.id, NodeModel.name)
            .join(NodeModel, folded(NodeModel.name) == folded(wanted.c.name))
            .where(_in_scope(scope), NodeModel.type == type_slug)
            .distinct(wanted.c.name)
            .order_by(wanted.c.name, NodeModel.id)
        )
        rows = await self._session.execute(stmt)
        return {given: (node_id, name) for given, node_id, name in rows}

    async def ids_with_name(
        self,
        type_slug: str,
        name: str,
        *,
        scope: ContentFilter,
        limit: int,
        ignore_case: bool = False,
    ) -> builtins.list[uuid.UUID]:
        """Return ids of non-deleted nodes of `type_slug` named exactly `name`."""
        logger.debug("finding nodes by name", type_slug=type_slug)
        named = (
            func.lower(NodeModel.name) == func.lower(name)
            if ignore_case
            else NodeModel.name == name
        )
        stmt = (
            select(NodeModel.id)
            .where(_in_scope(scope), NodeModel.type == type_slug, named)
            .order_by(NodeModel.id)
            .limit(limit)
        )
        return list((await self._session.execute(stmt)).scalars())

    async def count_with_attribute(
        self,
        type_slug: str,
        key: str,
        *,
        scope: ContentFilter,
        sub_key: str | None = None,
        value: str | None = None,
    ) -> int:
        """Count non-deleted nodes of `type_slug` whose attributes contain `key`."""
        logger.debug("counting nodes with attribute", type_slug=type_slug, key=key)
        stmt = (
            select(func.count())
            .select_from(NodeModel)
            .where(_in_scope(scope), NodeModel.type == type_slug)
        )
        if sub_key is None:
            stmt = stmt.where(NodeModel.attributes.has_key(key))
            if value is not None:
                # A string value, or a multiple-choice array holding it.
                stmt = stmt.where(
                    or_(
                        NodeModel.attributes.contains({key: value}),
                        NodeModel.attributes.contains({key: [value]}),
                    )
                )
        else:
            stmt = stmt.where(
                has_matching_row(NodeModel.attributes, key, sub_key, value)
            )
        result = await self._session.execute(stmt)
        return result.scalar_one()

    async def list_with_attribute(
        self,
        type_slug: str,
        key: str,
        *,
        scope: ContentFilter,
        sub_key: str | None = None,
        after: uuid.UUID | None,
        limit: int,
    ) -> builtins.list[Node]:
        """List non-deleted nodes of `type_slug` holding `key`, ordered by id."""
        logger.debug("listing nodes with attribute", type_slug=type_slug, key=key)
        stmt = select(NodeModel).where(_in_scope(scope), NodeModel.type == type_slug)
        if sub_key is None:
            stmt = stmt.where(NodeModel.attributes.has_key(key))
        else:
            stmt = stmt.where(
                has_matching_row(NodeModel.attributes, key, sub_key, None)
            )
        stmt = stmt.order_by(NodeModel.id).limit(limit)
        if after is not None:
            stmt = stmt.where(NodeModel.id > after)
        result = await self._session.execute(stmt)
        return await self._viewed([_to_domain(m) for m in result.scalars()], scope)

    async def list_with_item_field(
        self,
        type_slug: str,
        key: str,
        *,
        scope: ContentFilter,
        after: uuid.UUID | None,
        limit: int,
    ) -> builtins.list[Node]:
        """List non-deleted nodes of `type_slug` whose own overlay defines `key`."""
        logger.debug("listing nodes with item field", type_slug=type_slug, key=key)
        stmt = (
            select(NodeModel)
            .where(
                _in_scope(scope),
                NodeModel.type == type_slug,
                NodeModel.extra_schema["properties"].has_key(key),
            )
            .order_by(NodeModel.id)
            .limit(limit)
        )
        if after is not None:
            stmt = stmt.where(NodeModel.id > after)
        result = await self._session.execute(stmt)
        return await self._viewed([_to_domain(m) for m in result.scalars()], scope)

    async def list_attribute_values(
        self,
        type_slug: str,
        key: str,
        *,
        scope: ContentFilter,
        q: str | None = None,
        limit: int = 20,
    ) -> builtins.list[tuple[str, int]]:
        """Distinct string values of `key` on non-deleted nodes of `type_slug`."""
        logger.debug("listing attribute values", type_slug=type_slug, key=key)
        raw_value = NodeModel.attributes[key]
        value = raw_value.astext
        stmt = (
            select(value, func.count())
            .where(
                _in_scope(scope),
                NodeModel.type == type_slug,
                func.jsonb_typeof(raw_value) == "string",
            )
            .group_by(value)
        )
        if q is not None:
            stmt = stmt.where(unaccent_ilike(value, like_pattern(q)))
        stmt = stmt.order_by(func.count().desc(), value.asc()).limit(limit)
        result = await self._session.execute(stmt)
        return [(row[0], row[1]) for row in result.all()]

    async def item_fields(
        self, *, scope: ContentFilter, limit: int, type_slug: str | None = None
    ) -> builtins.list[ItemFieldUse]:
        """List the per-item fields declared in the overlays of live nodes."""
        logger.debug("listing item fields")
        properties = NodeModel.extra_schema["properties"]
        # jsonb_each raises on a non-object, so feed it `{}` instead.
        as_object = case(
            (func.jsonb_typeof(properties) == "object", properties),
            else_=cast(literal("{}"), JSONB),
        )
        fields = (
            func.jsonb_each(as_object)
            .table_valued(column("key", Text), column("value", JSONB), name="field")
            .lateral()
        )
        meta = fields.c.value[NAMESPACE]
        kind = meta["kind"].astext
        raw_title = fields.c.value["title"]
        title = func.nullif(
            case(
                (func.jsonb_typeof(raw_title) == "string", raw_title.astext),
                else_=None,
            ),
            "",
        )
        per_title = (
            select(
                fields.c.key.label("key"),
                kind.label("kind"),
                title.label("title"),
                func.count().label("n"),
            )
            .select_from(NodeModel)
            .join(fields, true())
            .where(
                _in_scope(scope),
                kind.in_(list(KIND_OPERATORS)),
                meta["archived"].is_distinct_from(cast(literal("true"), JSONB)),
                true() if type_slug is None else NodeModel.type == type_slug,
            )
            .group_by(fields.c.key, kind, title)
            .subquery()
        )
        total = func.sum(per_title.c.n)
        label = func.array_agg(
            aggregate_order_by(
                per_title.c.title, per_title.c.n.desc(), per_title.c.title
            )
        ).filter(per_title.c.title.is_not(None))
        stmt = (
            select(per_title.c.key, per_title.c.kind, total, label[1])
            .group_by(per_title.c.key, per_title.c.kind)
            .order_by(total.desc(), per_title.c.key.collate("C"), per_title.c.kind)
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return [
            ItemFieldUse(key=key, kind=kind_, label=name or key, count=int(count))
            for key, kind_, count, name in result.all()
        ]

    @staticmethod
    def _deleted(scope: ContentFilter) -> ColumnElement[bool]:
        """Soft-deleted rows the `scope` covers."""
        return and_(
            NodeModel.deleted_at.is_not(None), owned_by(NodeModel, scope.user_id)
        )

    async def get_deleted(
        self, node_id: uuid.UUID, *, scope: ContentFilter
    ) -> Node | None:
        """Return the soft-deleted node with `node_id`, or `None` if live or unseen."""
        stmt = (
            select(NodeModel)
            .where(self._deleted(scope), NodeModel.id == node_id)
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(stmt)).scalar_one_or_none()
        return None if model is None else _to_domain(model)

    async def list_deleted(
        self, *, scope: ContentFilter, page: PageRequest, q: str | None = None
    ) -> Page[Node]:
        """List soft-deleted nodes in `scope`, one page in the order `page` asks."""
        stmt = select(NodeModel).where(self._deleted(scope))
        match = contains_any(q, NodeModel.type, close=(NodeModel.name,))
        if match is not None:
            stmt = stmt.where(match)
        return await keyset_page(
            self._session,
            stmt,
            id_column=NodeModel.id,
            columns=_DELETED_SORT_COLUMNS,
            request=page,
            to_domain=_to_domain,
            with_total=True,
        )

    async def count_deleted(self, *, scope: ContentFilter) -> int:
        """Return the number of soft-deleted nodes in `scope`."""
        stmt = select(func.count()).select_from(NodeModel).where(self._deleted(scope))
        return (await self._session.execute(stmt)).scalar_one()

    async def purge(self, node_id: uuid.UUID) -> None:
        """Hard-delete the node row, live or soft-deleted; an unknown id is a no-op."""
        await self._session.execute(delete(NodeModel).where(NodeModel.id == node_id))
        await self._session.flush()

    async def list_deleted_before(
        self, cutoff: datetime, *, limit: int
    ) -> builtins.list[Node]:
        """List items soft-deleted before `cutoff`, oldest first (ties by id)."""
        stmt = (
            select(NodeModel)
            .where(NodeModel.deleted_at < cutoff)
            .order_by(NodeModel.deleted_at, NodeModel.id)
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]

    async def count_deleted_before(self, cutoff: datetime) -> int:
        """Return how many items were soft-deleted before `cutoff`, any owner."""
        stmt = (
            select(func.count())
            .select_from(NodeModel)
            .where(NodeModel.deleted_at < cutoff)
        )
        return (await self._session.execute(stmt)).scalar_one()

    async def has_any_of_type(self, type_slug: str, *, scope: ContentFilter) -> bool:
        """Return whether any item in `scope`, live or soft-deleted, has `type_slug`."""
        stmt = (
            select(NodeModel.id)
            .where(NodeModel.type == type_slug, owned_by(NodeModel, scope.user_id))
            .limit(1)
        )
        return (await self._session.execute(stmt)).first() is not None

    async def claim_orphaned(
        self, owner_id: uuid.UUID, *, legacy_owner_ids: frozenset[uuid.UUID]
    ) -> int:
        """Give `owner_id` every node with no owner or a legacy owner."""
        claimed = await claim_rows(self._session, NodeModel, owner_id, legacy_owner_ids)
        await claim_rows(self._session, NodePointModel, owner_id, legacy_owner_ids)
        return claimed
