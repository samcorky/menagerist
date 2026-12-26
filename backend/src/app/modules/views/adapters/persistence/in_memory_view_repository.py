from typing import TYPE_CHECKING

from app.shared_kernel.errors import ConflictError
from app.shared_kernel.paging import page_rows, timestamp_value
from app.shared_kernel.text import matches_text

if TYPE_CHECKING:
    import builtins
    import uuid
    from datetime import datetime

    from app.modules.views.domain.view import View, ViewKind
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest


class InMemoryViewRepository:
    """Dict-backed `ViewRepository` for tests."""

    def __init__(self) -> None:
        self._views: dict[uuid.UUID, View] = {}

    async def add(self, view: View) -> None:
        """Add a new view; `ConflictError` if a live one of the owner has the slug."""
        self._write(view)

    async def save(self, view: View) -> None:
        """Persist changes; `ConflictError` if another live view has the slug."""
        self._write(view)

    def _write(self, view: View) -> None:
        if not view.is_deleted and any(
            other.id != view.id
            and not other.is_deleted
            and (other.owner_id, other.slug) == (view.owner_id, view.slug)
            for other in self._views.values()
        ):
            raise ConflictError(f"A view with slug '{view.slug}' already exists")
        self._views[view.id] = view

    def _rows(self, scope: ContentFilter, *, deleted: bool) -> builtins.list[View]:
        """The views in `scope` that are deleted, or that are not, by id."""
        return sorted(
            (
                v
                for v in self._views.values()
                if v.is_deleted is deleted and scope.covers(v.owner_id)
            ),
            key=lambda v: v.id,
        )

    async def get(self, view_id: uuid.UUID, *, scope: ContentFilter) -> View | None:
        """Return the live view with `view_id` in `scope`, or `None`."""
        rows = self._rows(scope, deleted=False)
        return next((v for v in rows if v.id == view_id), None)

    async def get_by_slug(self, slug: str, *, scope: ContentFilter) -> View | None:
        """Return the live view with `slug` in `scope`, or `None`."""
        rows = self._rows(scope, deleted=False)
        return next((v for v in rows if v.slug.value == slug), None)

    async def list(
        self,
        *,
        scope: ContentFilter,
        page: PageRequest,
        q: str | None = None,
        kind: ViewKind | None = None,
    ) -> Page[View]:
        """Return one page of live views in `scope`, in the order `page` asks."""
        return page_rows(
            [
                v
                for v in self._rows(scope, deleted=False)
                if (kind is None or v.kind is kind) and matches_text(q, close=(v.name,))
            ],
            page,
            id_of=lambda v: v.id,
            values={
                "name": lambda v: v.name.lower(),
                "created_at": lambda v: timestamp_value(v.created_at),
                "updated_at": lambda v: timestamp_value(v.updated_at),
            },
        )

    async def list_every(self, *, scope: ContentFilter) -> builtins.list[View]:
        """List every view in `scope`, deleted ones included."""
        return [
            v
            for v in sorted(self._views.values(), key=lambda v: v.id)
            if scope.covers(v.owner_id)
        ]

    async def get_deleted(
        self, view_id: uuid.UUID, *, scope: ContentFilter
    ) -> View | None:
        """Return the soft-deleted view with `view_id`, or `None`."""
        rows = self._rows(scope, deleted=True)
        return next((v for v in rows if v.id == view_id), None)

    async def list_deleted(
        self, *, scope: ContentFilter, page: PageRequest, q: str | None = None
    ) -> Page[View]:
        """List soft-deleted views in `scope`, one page as `page` asks."""
        return page_rows(
            [
                v
                for v in self._rows(scope, deleted=True)
                if matches_text(q, close=(v.name,))
            ],
            page,
            id_of=lambda v: v.id,
            values={
                "deleted_at": lambda v: (
                    timestamp_value(v.deleted_at) if v.deleted_at else None
                ),
                "name": lambda v: v.name.lower(),
            },
        )

    async def purge(self, view_id: uuid.UUID) -> None:
        """Hard-delete the view, live or soft-deleted; unknown is a no-op."""
        self._views.pop(view_id, None)

    async def list_deleted_before(
        self, cutoff: datetime, *, limit: int
    ) -> builtins.list[View]:
        """List views soft-deleted before `cutoff`, oldest first (ties by id)."""
        return self._before(cutoff)[:limit]

    async def count_deleted_before(self, cutoff: datetime) -> int:
        """Return how many views were soft-deleted before `cutoff`, any owner."""
        return len(self._before(cutoff))

    def _before(self, cutoff: datetime) -> builtins.list[View]:
        return sorted(
            (
                v
                for v in self._views.values()
                if v.deleted_at is not None and v.deleted_at < cutoff
            ),
            key=lambda v: (v.deleted_at, v.id),
        )
