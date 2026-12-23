from typing import TYPE_CHECKING

import structlog
from sqlalchemy import delete, select

from app.modules.graph.adapters.persistence.models import NodeTypeModel
from app.modules.graph.domain.node_type import NodeType
from app.modules.graph.domain.type_settings import TypeSettings
from app.platform.keyset import keyset_page, text_column, timestamp_column
from app.platform.orm_mixins import claim_rows, owned_by
from app.platform.text_search import contains_any
from app.shared_kernel.slug import Slug

if TYPE_CHECKING:
    import builtins
    import uuid
    from datetime import datetime

    from sqlalchemy import Select
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest

logger = structlog.get_logger()

# What `list` can sort by; the names are fields of the API's item type response.
_SORT_COLUMNS = {
    "slug": text_column(NodeTypeModel.slug),
    "label": text_column(NodeTypeModel.label),
    "created_at": timestamp_column(NodeTypeModel.created_at),
    "updated_at": timestamp_column(NodeTypeModel.updated_at),
}


def _to_domain(model: NodeTypeModel) -> NodeType:
    """Convert an ORM row into the domain entity."""
    return NodeType(
        id=model.id,
        owner_id=model.owner_id,
        slug=Slug(model.slug),
        label=model.label,
        description=model.description,
        attributes_schema=model.attributes_schema,
        icon=model.icon,
        colour=model.colour,
        parent=model.parent,
        settings=TypeSettings.from_stored(model.settings),
        created_at=model.created_at,
        updated_at=model.updated_at,
        deleted_at=model.deleted_at,
    )


def _to_model(node_type: NodeType) -> NodeTypeModel:
    """Convert a domain entity into its ORM row."""
    return NodeTypeModel(
        id=node_type.id,
        owner_id=node_type.owner_id,
        slug=str(node_type.slug),
        label=node_type.label,
        description=node_type.description,
        attributes_schema=node_type.attributes_schema,
        icon=node_type.icon,
        colour=node_type.colour,
        parent=node_type.parent,
        settings=node_type.settings.to_stored(),
        created_at=node_type.created_at,
        updated_at=node_type.updated_at,
        deleted_at=node_type.deleted_at,
    )


class SqlAlchemyNodeTypeRepository:
    """Postgres-backed `NodeTypeRepository`, scoped to a single session/transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, node_type: NodeType) -> None:
        """Add a new node type."""
        logger.debug("adding node type", node_type_id=node_type.id)
        self._session.add(_to_model(node_type))
        await self._session.flush()

    async def save(self, node_type: NodeType) -> None:
        """Persist changes to an existing node type."""
        logger.debug("saving node type", node_type_id=node_type.id)
        await self._session.merge(_to_model(node_type))
        await self._session.flush()

    async def get(
        self, node_type_id: uuid.UUID, *, scope: ContentFilter
    ) -> NodeType | None:
        """Return the node type, or `None` if missing, deleted or outside `scope`."""
        logger.debug("fetching node type", node_type_id=node_type_id)
        stmt = select(NodeTypeModel).where(
            NodeTypeModel.id == node_type_id,
            NodeTypeModel.deleted_at.is_(None),
            owned_by(NodeTypeModel, scope.user_id),
        )
        model = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_domain(model) if model else None

    async def get_deleted(
        self, node_type_id: uuid.UUID, *, scope: ContentFilter
    ) -> NodeType | None:
        """Return the node type if it is deleted and inside `scope`, else `None`."""
        stmt = select(NodeTypeModel).where(
            NodeTypeModel.id == node_type_id,
            NodeTypeModel.deleted_at.is_not(None),
            owned_by(NodeTypeModel, scope.user_id),
        )
        model = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_domain(model) if model else None

    async def get_for_removal(
        self, node_type_id: uuid.UUID, *, scope: ContentFilter
    ) -> NodeType | None:
        """Like `get`, but take an exclusive row lock until the transaction ends."""
        stmt = (
            select(NodeTypeModel)
            .where(NodeTypeModel.id == node_type_id)
            .where(NodeTypeModel.deleted_at.is_(None))
            .where(owned_by(NodeTypeModel, scope.user_id))
            .with_for_update()
        )
        model = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_domain(model) if model else None

    async def get_by_slug(
        self, slug: str, *, scope: ContentFilter, guard_item_write: bool = False
    ) -> NodeType | None:
        """Return the node type with `slug` in `scope`, or `None` if missing or deleted.

        `guard_item_write` takes a key-share row lock: it conflicts only with the
        exclusive lock in `get_for_removal`, never with ordinary type edits.
        """
        logger.debug("fetching node type by slug", slug=slug)
        stmt = (
            select(NodeTypeModel)
            .where(NodeTypeModel.slug == slug)
            .where(NodeTypeModel.deleted_at.is_(None))
            .where(owned_by(NodeTypeModel, scope.user_id))
        )
        if guard_item_write:
            stmt = stmt.with_for_update(key_share=True)
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return _to_domain(model) if model else None

    async def list(
        self, *, scope: ContentFilter, page: PageRequest, q: str | None = None
    ) -> Page[NodeType]:
        """List non-deleted node types in `scope`, one page in the order `page` asks."""
        logger.debug("listing node types", page=page)
        stmt = (
            select(NodeTypeModel)
            .where(NodeTypeModel.deleted_at.is_(None))
            .where(owned_by(NodeTypeModel, scope.user_id))
        )
        return await self._page(stmt, page, q)

    async def page_subtypes(
        self,
        parent: str,
        *,
        scope: ContentFilter,
        page: PageRequest,
        q: str | None = None,
    ) -> Page[NodeType]:
        """One page of the non-deleted subtypes of the type with slug `parent`."""
        stmt = (
            select(NodeTypeModel)
            .where(NodeTypeModel.parent == parent)
            .where(NodeTypeModel.deleted_at.is_(None))
            .where(owned_by(NodeTypeModel, scope.user_id))
        )
        return await self._page(stmt, page, q)

    async def _page(
        self, stmt: Select[NodeTypeModel], page: PageRequest, q: str | None
    ) -> Page[NodeType]:
        match = contains_any(
            q,
            NodeTypeModel.slug,
            NodeTypeModel.description,
            close=(NodeTypeModel.label,),
        )
        if match is not None:
            stmt = stmt.where(match)
        return await keyset_page(
            self._session,
            stmt,
            id_column=NodeTypeModel.id,
            columns=_SORT_COLUMNS,
            request=page,
            to_domain=_to_domain,
            with_total=True,
        )

    async def list_subtypes(
        self, parent: str, *, scope: ContentFilter
    ) -> builtins.list[NodeType]:
        """List every non-deleted subtype of the type with slug `parent` in `scope`."""
        stmt = (
            select(NodeTypeModel)
            .where(NodeTypeModel.parent == parent)
            .where(NodeTypeModel.deleted_at.is_(None))
            .where(owned_by(NodeTypeModel, scope.user_id))
            .order_by(NodeTypeModel.id)
        )
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]

    async def list_deleted_before(
        self, cutoff: datetime, *, after: uuid.UUID | None, limit: int
    ) -> builtins.list[NodeType]:
        """List item types soft-deleted before `cutoff`, ordered by id after `after`."""
        stmt = (
            select(NodeTypeModel)
            .where(NodeTypeModel.deleted_at < cutoff)
            .order_by(NodeTypeModel.id)
            .limit(limit)
        )
        if after is not None:
            stmt = stmt.where(NodeTypeModel.id > after)
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]

    async def purge(self, node_type_id: uuid.UUID) -> None:
        """Hard-delete the row, live or soft-deleted; an unknown id is a no-op."""
        await self._session.execute(
            delete(NodeTypeModel).where(NodeTypeModel.id == node_type_id)
        )
        await self._session.flush()

    async def claim_orphaned(
        self, owner_id: uuid.UUID, *, legacy_owner_ids: frozenset[uuid.UUID]
    ) -> int:
        """Give `owner_id` every node type with no owner or a legacy owner."""
        return await claim_rows(
            self._session, NodeTypeModel, owner_id, legacy_owner_ids
        )
