from datetime import UTC, datetime
from typing import TYPE_CHECKING

import structlog
from sqlalchemy import ARRAY, UUID, any_, cast, delete, func, not_, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from app.modules.collections.adapters.persistence.models import (
    CollectionFavouriteModel,
    CollectionModel,
)
from app.modules.collections.domain.collection import (
    Collection,
    CollectionKind,
    Visibility,
)
from app.platform.keyset import keyset_page, text_column, timestamp_column
from app.platform.orm_mixins import claim_rows, owned_by
from app.platform.text_search import contains_any, contains_pattern, unaccent_ilike
from app.shared_kernel.errors import ConflictError
from app.shared_kernel.slug import Slug

if TYPE_CHECKING:
    import builtins
    import uuid

    from sqlalchemy import ColumnElement
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest

logger = structlog.get_logger()


# What `list_deleted` can sort by; the names are fields of the deleted response.
_DELETED_SORT_COLUMNS = {
    "deleted_at": timestamp_column(CollectionModel.deleted_at),
    "name": text_column(CollectionModel.name),
}

# What `list` can sort by; the names are fields of the API's collection response.
_SORT_COLUMNS = {
    "name": text_column(CollectionModel.name),
    "created_at": timestamp_column(CollectionModel.created_at),
    "updated_at": timestamp_column(CollectionModel.updated_at),
}


def _in_scope(scope: ContentFilter) -> ColumnElement[bool]:
    """Live collections whose owner is inside `scope`."""
    return CollectionModel.deleted_at.is_(None) & owned_by(
        CollectionModel, scope.user_id
    )


def _favourite_clause(scope: ContentFilter, favourite: bool) -> ColumnElement[bool]:
    """Collections the scope's person has favourited, or those they have not."""
    favourited = CollectionModel.id.in_(
        select(CollectionFavouriteModel.collection_id).where(
            CollectionFavouriteModel.user_id == scope.user_id
        )
    )
    return favourited if favourite else not_(favourited)


def _to_domain(model: CollectionModel) -> Collection:
    """Convert an ORM row into the domain entity."""
    return Collection(
        id=model.id,
        name=model.name,
        slug=Slug(model.slug),
        description=model.description,
        kind=CollectionKind(model.kind),
        owner_id=model.owner_id,
        visibility=Visibility(model.visibility),
        definition=model.definition,
        summary=model.summary,
        created_at=model.created_at,
        updated_at=model.updated_at,
        deleted_at=model.deleted_at,
    )


def _to_model(collection: Collection) -> CollectionModel:
    """Convert a domain entity into its ORM row."""
    return CollectionModel(
        id=collection.id,
        name=collection.name,
        slug=str(collection.slug),
        description=collection.description,
        kind=collection.kind.value,
        owner_id=collection.owner_id,
        visibility=collection.visibility.value,
        definition=collection.definition,
        summary=collection.summary,
        created_at=collection.created_at,
        updated_at=collection.updated_at,
        deleted_at=collection.deleted_at,
    )


class SqlAlchemyCollectionRepository:
    """Postgres-backed `CollectionRepository`, scoped to one session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, collection: Collection) -> None:
        """Add a new collection.

        Raises:
            ConflictError: If a live collection of the same owner uses the slug.
        """
        logger.debug("adding collection", collection_id=collection.id)
        try:
            # A savepoint keeps the session usable after a rejected insert.
            async with self._session.begin_nested():
                self._session.add(_to_model(collection))
        except IntegrityError as exc:
            raise ConflictError(
                f"A collection with slug '{collection.slug}' already exists"
            ) from exc

    async def save(self, collection: Collection) -> None:
        """Persist changes to an existing collection, including soft deletion.

        Raises:
            ConflictError: If a live collection of the same owner uses the slug.
        """
        logger.debug("saving collection", collection_id=collection.id)
        try:
            # A savepoint keeps the session usable after a rejected write.
            async with self._session.begin_nested():
                await self._session.merge(_to_model(collection))
                await self._session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                f"A collection with slug '{collection.slug}' already exists"
            ) from exc

    async def get(
        self, collection_id: uuid.UUID, *, scope: ContentFilter
    ) -> Collection | None:
        """Return the live collection with `collection_id` in `scope`, or `None`."""
        stmt = (
            select(CollectionModel)
            .where(_in_scope(scope), CollectionModel.id == collection_id)
            # A read session may outlive a commit made through another session.
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(stmt)).scalar_one_or_none()
        if model is None:
            return None
        return (await self._viewed([_to_domain(model)], scope))[0]

    async def _viewed(
        self, collections: builtins.list[Collection], scope: ContentFilter
    ) -> builtins.list[Collection]:
        """Mark each collection with whether the scope's person has favourited it."""
        if scope.user_id is None or not collections:
            return collections
        found = await self._session.execute(
            select(CollectionFavouriteModel.collection_id).where(
                CollectionFavouriteModel.user_id == scope.user_id,
                CollectionFavouriteModel.collection_id
                == any_(cast([c.id for c in collections], ARRAY(UUID))),
            )
        )
        favourited = set(found.scalars())
        for collection in collections:
            collection.favourite = collection.id in favourited
        return collections

    async def set_favourite(
        self, collection_id: uuid.UUID, favourite: bool, *, scope: ContentFilter
    ) -> None:
        """Favourite or unfavourite a live collection for the scope's person."""
        if scope.user_id is None:
            msg = "A favourite belongs to one person; the scope names none."
            raise ValueError(msg)
        visible = await self._session.execute(
            select(CollectionModel.id).where(
                _in_scope(scope), CollectionModel.id == collection_id
            )
        )
        if visible.scalar_one_or_none() is None:
            return
        if favourite:
            await self._session.execute(
                insert(CollectionFavouriteModel)
                .values(
                    user_id=scope.user_id,
                    collection_id=collection_id,
                    created_at=datetime.now(UTC),
                )
                .on_conflict_do_nothing()
            )
        else:
            await self._session.execute(
                delete(CollectionFavouriteModel).where(
                    CollectionFavouriteModel.user_id == scope.user_id,
                    CollectionFavouriteModel.collection_id == collection_id,
                )
            )
        await self._session.flush()

    async def get_by_slug(
        self, slug: str, *, scope: ContentFilter
    ) -> Collection | None:
        """Return the live collection with `slug` in `scope`, or `None`.

        Slugs are unique per owner, so under `everyone()` the lowest id wins.
        """
        stmt = (
            select(CollectionModel)
            .where(_in_scope(scope), CollectionModel.slug == slug)
            .order_by(CollectionModel.id)
            .limit(1)
        )
        model = (await self._session.execute(stmt)).scalar_one_or_none()
        if model is None:
            return None
        return (await self._viewed([_to_domain(model)], scope))[0]

    async def list(
        self,
        *,
        scope: ContentFilter,
        page: PageRequest,
        q: str | None = None,
        kind: CollectionKind | None = None,
        favourite: bool | None = None,
    ) -> Page[Collection]:
        """Return one page of live collections in `scope`, in the order `page` asks.

        A non-blank `q` keeps collections whose name or description contains it,
        ignoring case and accents. A `kind` keeps only collections of that kind. A
        `favourite` keeps only the scope's person's favourites (true) or the rest.
        """
        stmt = select(CollectionModel).where(_in_scope(scope))
        if kind is not None:
            stmt = stmt.where(CollectionModel.kind == kind.value)
        if favourite is not None:
            stmt = stmt.where(_favourite_clause(scope, favourite))
        needle = (q or "").strip()
        if needle:
            pattern = contains_pattern(needle)
            stmt = stmt.where(
                unaccent_ilike(CollectionModel.name, pattern)
                | unaccent_ilike(CollectionModel.description, pattern)
            )
        found = await keyset_page(
            self._session,
            stmt,
            id_column=CollectionModel.id,
            columns=_SORT_COLUMNS,
            request=page,
            to_domain=_to_domain,
            with_total=True,
        )
        await self._viewed(found.items, scope)
        return found

    @staticmethod
    def _deleted(scope: ContentFilter) -> ColumnElement[bool]:
        """Soft-deleted collections whose owner is inside `scope`."""
        return CollectionModel.deleted_at.is_not(None) & owned_by(
            CollectionModel, scope.user_id
        )

    async def list_with_stored_queries(
        self, *, scope: ContentFilter
    ) -> builtins.list[Collection]:
        """List collections, deleted ones included, holding a definition or totals."""
        stmt = (
            select(CollectionModel)
            .where(owned_by(CollectionModel, scope.user_id))
            .where(
                or_(
                    CollectionModel.definition.is_not(None),
                    CollectionModel.summary.is_not(None),
                )
            )
        )
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]

    async def get_deleted(
        self, collection_id: uuid.UUID, *, scope: ContentFilter
    ) -> Collection | None:
        """Return the soft-deleted collection with `collection_id`, or `None`."""
        stmt = (
            select(CollectionModel)
            .where(self._deleted(scope), CollectionModel.id == collection_id)
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(stmt)).scalar_one_or_none()
        return None if model is None else _to_domain(model)

    async def list_deleted(
        self, *, scope: ContentFilter, page: PageRequest, q: str | None = None
    ) -> Page[Collection]:
        """List soft-deleted collections in `scope`, one page as `page` asks."""
        stmt = select(CollectionModel).where(self._deleted(scope))
        match = contains_any(q, CollectionModel.name)
        if match is not None:
            stmt = stmt.where(match)
        return await keyset_page(
            self._session,
            stmt,
            id_column=CollectionModel.id,
            columns=_DELETED_SORT_COLUMNS,
            request=page,
            to_domain=_to_domain,
            with_total=True,
        )

    async def count_deleted(self, *, scope: ContentFilter) -> int:
        """Return the number of soft-deleted collections in `scope`."""
        stmt = (
            select(func.count())
            .select_from(CollectionModel)
            .where(self._deleted(scope))
        )
        return (await self._session.execute(stmt)).scalar_one()

    async def purge(self, collection_id: uuid.UUID) -> None:
        """Hard-delete the collection row, live or soft-deleted; unknown is a no-op."""
        await self._session.execute(
            delete(CollectionModel).where(CollectionModel.id == collection_id)
        )
        await self._session.flush()

    async def list_deleted_before(
        self, cutoff: datetime, *, limit: int
    ) -> builtins.list[Collection]:
        """List collections soft-deleted before `cutoff`, oldest first (ties by id)."""
        stmt = (
            select(CollectionModel)
            .where(CollectionModel.deleted_at < cutoff)
            .order_by(CollectionModel.deleted_at, CollectionModel.id)
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]

    async def count_deleted_before(self, cutoff: datetime) -> int:
        """Return how many collections were soft-deleted before `cutoff`, any owner."""
        stmt = (
            select(func.count())
            .select_from(CollectionModel)
            .where(CollectionModel.deleted_at < cutoff)
        )
        return (await self._session.execute(stmt)).scalar_one()

    async def claim_orphaned(
        self, owner_id: uuid.UUID, *, legacy_owner_ids: frozenset[uuid.UUID]
    ) -> int:
        """Give `owner_id` every collection with no owner or a legacy owner."""
        return await claim_rows(
            self._session, CollectionModel, owner_id, legacy_owner_ids
        )
