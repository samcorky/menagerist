from typing import TYPE_CHECKING

import structlog
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.modules.views.adapters.persistence.models import ViewModel
from app.modules.views.domain.view import View, ViewKind
from app.platform.keyset import keyset_page, text_column, timestamp_column
from app.platform.orm_mixins import owned_by
from app.platform.text_search import contains_any
from app.shared_kernel.errors import ConflictError
from app.shared_kernel.slug import Slug

if TYPE_CHECKING:
    import builtins
    import uuid
    from datetime import datetime

    from sqlalchemy import ColumnElement
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest

logger = structlog.get_logger()

# What `list` can sort by; the names are fields of the API's view response.
_SORT_COLUMNS = {
    "name": text_column(ViewModel.name),
    "created_at": timestamp_column(ViewModel.created_at),
    "updated_at": timestamp_column(ViewModel.updated_at),
}
# What `list_deleted` can sort by; the names are fields of the deleted response.
_DELETED_SORT_COLUMNS = {
    "deleted_at": timestamp_column(ViewModel.deleted_at),
    "name": text_column(ViewModel.name),
}


def _live(scope: ContentFilter) -> ColumnElement[bool]:
    """Live views whose owner is inside `scope`."""
    return ViewModel.deleted_at.is_(None) & owned_by(ViewModel, scope.user_id)


def _deleted(scope: ContentFilter) -> ColumnElement[bool]:
    """Soft-deleted views whose owner is inside `scope`."""
    return ViewModel.deleted_at.is_not(None) & owned_by(ViewModel, scope.user_id)


def _to_domain(model: ViewModel) -> View:
    """Convert an ORM row into the domain entity."""
    return View(
        id=model.id,
        name=model.name,
        slug=Slug(model.slug),
        owner_id=model.owner_id,
        kind=ViewKind(model.kind),
        setup=model.setup,
        created_at=model.created_at,
        updated_at=model.updated_at,
        deleted_at=model.deleted_at,
    )


def _to_model(view: View) -> ViewModel:
    """Convert a domain entity into its ORM row."""
    return ViewModel(
        id=view.id,
        name=view.name,
        slug=str(view.slug),
        owner_id=view.owner_id,
        kind=view.kind.value,
        setup=view.setup,
        created_at=view.created_at,
        updated_at=view.updated_at,
        deleted_at=view.deleted_at,
    )


class SqlAlchemyViewRepository:
    """Postgres-backed `ViewRepository`, scoped to one session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, view: View) -> None:
        """Add a new view; `ConflictError` if a live one of the owner has the slug."""
        logger.debug("adding view", view_id=view.id)
        await self._write(view)

    async def save(self, view: View) -> None:
        """Persist changes; `ConflictError` if another live view has the slug."""
        logger.debug("saving view", view_id=view.id)
        await self._write(view)

    async def _write(self, view: View) -> None:
        try:
            # A savepoint keeps the session usable after a rejected write.
            async with self._session.begin_nested():
                await self._session.merge(_to_model(view))
                await self._session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                f"A view with slug '{view.slug}' already exists"
            ) from exc

    async def _one(self, *where: ColumnElement[bool]) -> View | None:
        """The first view `where` keeps, by id, or `None`."""
        stmt = (
            select(ViewModel)
            .where(*where)
            .order_by(ViewModel.id)
            .limit(1)
            # A read session may outlive a commit made through another session.
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(stmt)).scalar_one_or_none()
        return None if model is None else _to_domain(model)

    async def get(self, view_id: uuid.UUID, *, scope: ContentFilter) -> View | None:
        """Return the live view with `view_id` in `scope`, or `None`."""
        return await self._one(_live(scope), ViewModel.id == view_id)

    async def get_by_slug(self, slug: str, *, scope: ContentFilter) -> View | None:
        """Return the live view with `slug` in `scope`, or `None`.

        Slugs are unique per owner, so under `everyone()` the lowest id wins.
        """
        return await self._one(_live(scope), ViewModel.slug == slug)

    async def list(
        self,
        *,
        scope: ContentFilter,
        page: PageRequest,
        q: str | None = None,
        kind: ViewKind | None = None,
    ) -> Page[View]:
        """Return one page of live views in `scope`, in the order `page` asks."""
        stmt = select(ViewModel).where(_live(scope))
        if kind is not None:
            stmt = stmt.where(ViewModel.kind == kind.value)
        match = contains_any(q, close=(ViewModel.name,))
        if match is not None:
            stmt = stmt.where(match)
        return await keyset_page(
            self._session,
            stmt,
            id_column=ViewModel.id,
            columns=_SORT_COLUMNS,
            request=page,
            to_domain=_to_domain,
            with_total=True,
        )

    async def list_every(self, *, scope: ContentFilter) -> builtins.list[View]:
        """List every view in `scope`, deleted ones included."""
        stmt = (
            select(ViewModel)
            .where(owned_by(ViewModel, scope.user_id))
            .order_by(ViewModel.id)
        )
        return [_to_domain(m) for m in (await self._session.execute(stmt)).scalars()]

    async def get_deleted(
        self, view_id: uuid.UUID, *, scope: ContentFilter
    ) -> View | None:
        """Return the soft-deleted view with `view_id`, or `None`."""
        return await self._one(_deleted(scope), ViewModel.id == view_id)

    async def list_deleted(
        self, *, scope: ContentFilter, page: PageRequest, q: str | None = None
    ) -> Page[View]:
        """List soft-deleted views in `scope`, one page as `page` asks."""
        stmt = select(ViewModel).where(_deleted(scope))
        match = contains_any(q, close=(ViewModel.name,))
        if match is not None:
            stmt = stmt.where(match)
        return await keyset_page(
            self._session,
            stmt,
            id_column=ViewModel.id,
            columns=_DELETED_SORT_COLUMNS,
            request=page,
            to_domain=_to_domain,
            with_total=True,
        )

    async def purge(self, view_id: uuid.UUID) -> None:
        """Hard-delete the view, live or soft-deleted; unknown is a no-op."""
        await self._session.execute(delete(ViewModel).where(ViewModel.id == view_id))
        await self._session.flush()

    async def list_deleted_before(
        self, cutoff: datetime, *, limit: int
    ) -> builtins.list[View]:
        """List views soft-deleted before `cutoff`, oldest first (ties by id)."""
        stmt = (
            select(ViewModel)
            .where(ViewModel.deleted_at < cutoff)
            .order_by(ViewModel.deleted_at, ViewModel.id)
            .limit(limit)
        )
        return [_to_domain(m) for m in (await self._session.execute(stmt)).scalars()]

    async def count_deleted_before(self, cutoff: datetime) -> int:
        """Return how many views were soft-deleted before `cutoff`, any owner."""
        stmt = (
            select(func.count())
            .select_from(ViewModel)
            .where(ViewModel.deleted_at < cutoff)
        )
        return (await self._session.execute(stmt)).scalar_one()
