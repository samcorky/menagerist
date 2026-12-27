from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import (
    and_,
    any_,
    cast,
    column,
    delete,
    exists,
    func,
    literal,
    or_,
    select,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID

from app.modules.graph.adapters.persistence.models import EdgeModel, EdgePointModel
from app.modules.graph.adapters.persistence.node_points import write_edge_points
from app.modules.graph.adapters.persistence.query_sql import (
    after_clause,
    compile_edge_where,
    edge_text,
    order_by,
    sort_expressions,
)
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.query import EdgeHit
from app.platform.keyset import keyset_page, text_column, timestamp_column
from app.platform.orm_mixins import claim_rows, owned_by

if TYPE_CHECKING:
    import builtins
    import uuid
    from collections.abc import Collection

    from sqlalchemy import ColumnElement, Select, SQLColumnExpression
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.graph.domain.query import Cursor, ResolvedQuery
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest

logger = structlog.get_logger()

# What `list` can sort by; the names are fields of the API's connection response.
_SORT_COLUMNS = {
    "type": text_column(EdgeModel.type),
    "created_at": timestamp_column(EdgeModel.created_at),
    "updated_at": timestamp_column(EdgeModel.updated_at),
    "deleted_at": timestamp_column(EdgeModel.deleted_at),
}


def _has_matching_row(
    attributes: SQLColumnExpression[Any], key: str, sub_key: str, value: str | None
) -> ColumnElement[bool]:
    """Whether any row of group array `key` holds `sub_key`, optionally == `value`."""
    elements = func.jsonb_array_elements(attributes[key]).table_valued(
        column("value", JSONB), name="elem"
    )
    row = elements.c.value
    conditions = [row.has_key(sub_key)]
    if value is not None:
        conditions.append(row.contains({sub_key: value}))
    return exists(select(literal(1)).select_from(elements).where(*conditions))


def _to_domain(model: EdgeModel) -> Edge:
    """Convert an ORM row into the domain entity."""
    return Edge(
        id=model.id,
        owner_id=model.owner_id,
        source_id=model.source_id,
        target_id=model.target_id,
        type=model.type,
        attributes=model.attributes,
        created_at=model.created_at,
        updated_at=model.updated_at,
        deleted_at=model.deleted_at,
    )


def _to_model(edge: Edge) -> EdgeModel:
    """Convert a domain entity into its ORM row."""
    return EdgeModel(
        id=edge.id,
        owner_id=edge.owner_id,
        source_id=edge.source_id,
        target_id=edge.target_id,
        type=edge.type,
        attributes=edge.attributes,
        created_at=edge.created_at,
        updated_at=edge.updated_at,
        deleted_at=edge.deleted_at,
    )


def _in_scope(scope: ContentFilter) -> ColumnElement[bool]:
    """The one visibility predicate: live edges the `scope` covers.

    Edges with no owner are visible only under `everyone()`.
    """
    return and_(EdgeModel.deleted_at.is_(None), owned_by(EdgeModel, scope.user_id))


def _at_item(node_id: uuid.UUID | None) -> ColumnElement[bool]:
    """Edges to or from the item, or every edge with none."""
    if node_id is None:
        return true()
    return or_(EdgeModel.source_id == node_id, EdgeModel.target_id == node_id)


def _deleted_in_scope(scope: ContentFilter) -> ColumnElement[bool]:
    """The soft-deleted edges the `scope` covers."""
    return and_(EdgeModel.deleted_at.is_not(None), owned_by(EdgeModel, scope.user_id))


class SqlAlchemyEdgeRepository:
    """Postgres-backed `EdgeRepository`, scoped to a single session/transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, edge: Edge) -> None:
        """Add a new edge.

        Flushes immediately for the same reason `SqlAlchemyNodeRepository.add`
        does - keeps later reads/writes in the same unit of work consistent.
        """
        logger.debug("adding edge", edge_id=edge.id)
        self._session.add(_to_model(edge))
        await self._session.flush()
        await write_edge_points(self._session, edge.id, edge.owner_id, edge.attributes)

    async def save(self, edge: Edge) -> None:
        """Persist changes to an existing edge."""
        logger.debug("saving edge", edge_id=edge.id)
        await self._session.merge(_to_model(edge))
        await self._session.flush()
        await write_edge_points(self._session, edge.id, edge.owner_id, edge.attributes)

    async def get(self, edge_id: uuid.UUID, *, scope: ContentFilter) -> Edge | None:
        """Return the edge with `edge_id`, or `None` if missing, deleted or unseen."""
        logger.debug("fetching edge", edge_id=edge_id)
        result = await self._session.execute(
            select(EdgeModel).where(_in_scope(scope), EdgeModel.id == edge_id)
        )
        model = result.scalar_one_or_none()
        return None if model is None else _to_domain(model)

    async def with_ids(
        self, edge_ids: Collection[uuid.UUID], *, scope: ContentFilter
    ) -> builtins.list[Edge]:
        """Return the edges with those ids, without any missing, deleted or unseen."""
        stmt = select(EdgeModel).where(_in_scope(scope), EdgeModel.id.in_(edge_ids))
        return [_to_domain(m) for m in (await self._session.execute(stmt)).scalars()]

    async def get_deleted(
        self, edge_id: uuid.UUID, *, scope: ContentFilter
    ) -> Edge | None:
        """Return the soft-deleted edge with `edge_id`, or `None` if live or unseen."""
        result = await self._session.execute(
            select(EdgeModel).where(_deleted_in_scope(scope), EdgeModel.id == edge_id)
        )
        model = result.scalar_one_or_none()
        return None if model is None else _to_domain(model)

    async def list_deleted(
        self, *, scope: ContentFilter, page: PageRequest, q: str | None = None
    ) -> Page[Edge]:
        """List soft-deleted edges in `scope`, one page in the order `page` asks."""
        return await self._page(
            select(EdgeModel).where(_deleted_in_scope(scope)), page, q
        )

    async def list_for_node(
        self,
        node_id: uuid.UUID,
        *,
        scope: ContentFilter,
        after: uuid.UUID | None,
        limit: int,
    ) -> list[Edge]:
        """List non-deleted edge where `node_id` is the source or target."""
        logger.debug("listing edges for node", node_id=node_id)
        stmt = (
            select(EdgeModel)
            .where(
                _in_scope(scope),
                or_(EdgeModel.source_id == node_id, EdgeModel.target_id == node_id),
            )
            .order_by(EdgeModel.id)
            .limit(limit)
        )
        if after is not None:
            stmt = stmt.where(EdgeModel.id > after)
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]

    async def between(
        self,
        node_ids: Collection[uuid.UUID],
        *,
        scope: ContentFilter,
        limit: int,
        relationships: Collection[str] | None = None,
        other_ends: Collection[uuid.UUID] | None = None,
    ) -> builtins.list[Edge]:
        """Live edges with both ends in `node_ids`, by id, at most `limit`."""
        logger.debug("listing edges between nodes", nodes=len(node_ids))
        source, target = EdgeModel.source_id, EdgeModel.target_id
        near = cast(list(node_ids), ARRAY(UUID))
        joined = and_(source == any_(near), target == any_(near))
        if other_ends is not None:
            far = cast(list(other_ends), ARRAY(UUID))
            joined = or_(
                and_(source == any_(near), target == any_(far)),
                and_(target == any_(near), source == any_(far)),
            )
        stmt = (
            select(EdgeModel)
            .where(_in_scope(scope), joined)
            .order_by(EdgeModel.id)
            .limit(limit)
        )
        if relationships is not None:
            stmt = stmt.where(EdgeModel.type.in_(relationships))
        return [_to_domain(m) for m in (await self._session.execute(stmt)).scalars()]

    async def list(
        self,
        *,
        scope: ContentFilter,
        page: PageRequest,
        q: str | None = None,
        node_id: uuid.UUID | None = None,
        type_slug: str | None = None,
        source_id: uuid.UUID | None = None,
        target_id: uuid.UUID | None = None,
    ) -> Page[Edge]:
        """List non-deleted edges in `scope`, one page in the order `page` asks."""
        logger.debug("listing edges", page=page)
        stmt = select(EdgeModel).where(_in_scope(scope))
        if node_id is not None:
            stmt = stmt.where(
                or_(EdgeModel.source_id == node_id, EdgeModel.target_id == node_id)
            )
        if type_slug is not None:
            stmt = stmt.where(EdgeModel.type == type_slug)
        if source_id is not None:
            stmt = stmt.where(EdgeModel.source_id == source_id)
        if target_id is not None:
            stmt = stmt.where(EdgeModel.target_id == target_id)
        return await self._page(stmt, page, q)

    async def page_for_node(
        self,
        node_id: uuid.UUID,
        *,
        scope: ContentFilter,
        page: PageRequest,
        q: str | None = None,
    ) -> Page[Edge]:
        """One page of the non-deleted edges where `node_id` is source or target."""
        logger.debug("listing a page of edges for node", node_id=node_id)
        stmt = select(EdgeModel).where(
            _in_scope(scope),
            or_(EdgeModel.source_id == node_id, EdgeModel.target_id == node_id),
        )
        return await self._page(stmt, page, q)

    async def _page(
        self, stmt: Select[EdgeModel], page: PageRequest, q: str | None
    ) -> Page[Edge]:
        if needle := (q or "").strip():
            stmt = stmt.where(edge_text(needle))
        return await keyset_page(
            self._session,
            stmt,
            id_column=EdgeModel.id,
            columns=_SORT_COLUMNS,
            request=page,
            to_domain=_to_domain,
            with_total=True,
        )

    async def retype(self, old: str, new: str, *, scope: ContentFilter) -> int:
        """Move connections of type `old`, deleted ones included, to type `new`."""
        stmt = (
            update(EdgeModel)
            .where(EdgeModel.type == old, owned_by(EdgeModel, scope.user_id))
            .values(type=new, updated_at=datetime.now(UTC))
            .returning(EdgeModel.id)
        )
        return len((await self._session.execute(stmt)).all())

    async def has_edges_of_type(self, type_slug: str, *, scope: ContentFilter) -> bool:
        """Return True if any non-deleted edges reference `type_slug`."""
        logger.debug("checking edges of type", type_slug=type_slug)
        stmt = select(exists().where(_in_scope(scope), EdgeModel.type == type_slug))
        result = await self._session.execute(stmt)
        return result.scalar_one()

    async def count_with_attribute(
        self,
        type_slug: str,
        key: str,
        *,
        scope: ContentFilter,
        sub_key: str | None = None,
        value: str | None = None,
    ) -> int:
        """Count non-deleted edges of `type_slug` whose attributes contain `key`."""
        logger.debug("counting edges with attribute", type_slug=type_slug, key=key)
        stmt = (
            select(func.count())
            .select_from(EdgeModel)
            .where(_in_scope(scope), EdgeModel.type == type_slug)
        )
        if sub_key is None:
            stmt = stmt.where(EdgeModel.attributes.has_key(key))
            if value is not None:
                # A string value, or a multiple-choice array holding it.
                stmt = stmt.where(
                    or_(
                        EdgeModel.attributes.contains({key: value}),
                        EdgeModel.attributes.contains({key: [value]}),
                    )
                )
        else:
            stmt = stmt.where(
                _has_matching_row(EdgeModel.attributes, key, sub_key, value)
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
    ) -> builtins.list[Edge]:
        """List non-deleted edges of `type_slug` holding `key`, ordered by id."""
        logger.debug("listing edges with attribute", type_slug=type_slug, key=key)
        stmt = select(EdgeModel).where(_in_scope(scope), EdgeModel.type == type_slug)
        if sub_key is None:
            stmt = stmt.where(EdgeModel.attributes.has_key(key))
        else:
            stmt = stmt.where(
                _has_matching_row(EdgeModel.attributes, key, sub_key, None)
            )
        stmt = stmt.order_by(EdgeModel.id).limit(limit)
        if after is not None:
            stmt = stmt.where(EdgeModel.id > after)
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]

    async def purge(self, edge_id: uuid.UUID) -> None:
        """Hard-delete the edge row, live or soft-deleted; an unknown id is a no-op."""
        await self._session.execute(delete(EdgeModel).where(EdgeModel.id == edge_id))
        await self._session.flush()

    async def ids_for_node(self, node_id: uuid.UUID) -> builtins.list[uuid.UUID]:
        """The ids of every edge, live or soft-deleted, touching `node_id`."""
        result = await self._session.scalars(
            select(EdgeModel.id).where(
                or_(EdgeModel.source_id == node_id, EdgeModel.target_id == node_id)
            )
        )
        return list(result)

    async def purge_for_node(self, node_id: uuid.UUID) -> None:
        """Hard-delete every edge, live or soft-deleted, touching `node_id`."""
        await self._session.execute(
            delete(EdgeModel).where(
                or_(EdgeModel.source_id == node_id, EdgeModel.target_id == node_id)
            )
        )
        await self._session.flush()

    async def list_deleted_before(
        self, cutoff: datetime, *, limit: int
    ) -> builtins.list[Edge]:
        """List connections soft-deleted before `cutoff`, oldest first (ties by id)."""
        stmt = (
            select(EdgeModel)
            .where(EdgeModel.deleted_at < cutoff)
            .order_by(EdgeModel.deleted_at, EdgeModel.id)
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]

    async def count_deleted_before(self, cutoff: datetime) -> int:
        """Return how many connections were soft-deleted before `cutoff`, any owner."""
        stmt = (
            select(func.count())
            .select_from(EdgeModel)
            .where(EdgeModel.deleted_at < cutoff)
        )
        return (await self._session.execute(stmt)).scalar_one()

    async def has_any_of_type(self, type_slug: str, *, scope: ContentFilter) -> bool:
        """Return whether any connection in `scope`, live or deleted, has the type."""
        stmt = select(
            exists().where(
                EdgeModel.type == type_slug, owned_by(EdgeModel, scope.user_id)
            )
        )
        return bool((await self._session.execute(stmt)).scalar())

    async def claim_orphaned(
        self, owner_id: uuid.UUID, *, legacy_owner_ids: frozenset[uuid.UUID]
    ) -> int:
        """Give `owner_id` every connection with no owner or a legacy owner."""
        await claim_rows(self._session, EdgePointModel, owner_id, legacy_owner_ids)
        return await claim_rows(self._session, EdgeModel, owner_id, legacy_owner_ids)

    async def search(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        after: Cursor | None,
        limit: int,
        node_id: uuid.UUID | None = None,
    ) -> builtins.list[EdgeHit]:
        """Return one page of live edges matching the query, in its order."""
        logger.debug("searching edges", after=after, limit=limit)
        exprs = sort_expressions(resolved, edges=True)
        stmt = select(EdgeModel, *exprs).where(_in_scope(scope), _at_item(node_id))
        where = compile_edge_where(resolved)
        if where is not None:
            stmt = stmt.where(where)
        if after is not None:
            stmt = stmt.where(after_clause(resolved, exprs, after, EdgeModel.id))
        stmt = stmt.order_by(*order_by(resolved, exprs, EdgeModel.id)).limit(limit)
        rows = (await self._session.execute(stmt)).all()
        return [
            EdgeHit(edge=_to_domain(row[0]), sort_values=tuple(row[1:])) for row in rows
        ]

    async def search_count(
        self,
        *,
        scope: ContentFilter,
        resolved: ResolvedQuery,
        limit: int | None = None,
        node_id: uuid.UUID | None = None,
    ) -> int:
        """Return how many live edges in `scope` match the query, up to `limit`."""
        matches = select(EdgeModel.id).where(_in_scope(scope), _at_item(node_id))
        where = compile_edge_where(resolved)
        if where is not None:
            matches = matches.where(where)
        if limit is not None:
            matches = matches.limit(limit)
        stmt = select(func.count()).select_from(matches.subquery())
        return int((await self._session.execute(stmt)).scalar_one())
