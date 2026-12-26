from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import builtins
    import uuid
    from datetime import datetime

    from app.modules.views.domain.view import View, ViewKind
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest


class ViewRepository(Protocol):
    """Access to saved views, independent of storage backend.

    Reads return live (non-deleted) views only, unless they say otherwise, inside the
    given scope.
    """

    async def add(self, view: View) -> None:
        """Add a new view.

        Raises:
            ConflictError: If a live view of the same owner has the slug.
        """
        ...

    async def save(self, view: View) -> None:
        """Persist changes to an existing view, including soft deletion.

        Raises:
            ConflictError: If another live view of the same owner has the slug.
        """
        ...

    async def get(self, view_id: uuid.UUID, *, scope: ContentFilter) -> View | None:
        """Return the live view with `view_id` in `scope`, or `None`."""
        ...

    async def get_by_slug(self, slug: str, *, scope: ContentFilter) -> View | None:
        """Return the live view with `slug` in `scope`, or `None`."""
        ...

    async def list(
        self,
        *,
        scope: ContentFilter,
        page: PageRequest,
        q: str | None = None,
        kind: ViewKind | None = None,
    ) -> Page[View]:
        """Return one page of live views in `scope`, in the order `page` asks.

        The sort keys are `name` (ignoring case), `created_at` and `updated_at`; with
        none, the order is by id. A non-blank `q` keeps views whose name contains it,
        ignoring case and accents. A `kind` keeps only views of that kind.
        """
        ...

    async def list_every(self, *, scope: ContentFilter) -> builtins.list[View]:
        """List every view in `scope`, deleted ones included, to rewrite them."""
        ...

    async def get_deleted(
        self, view_id: uuid.UUID, *, scope: ContentFilter
    ) -> View | None:
        """Return the soft-deleted view with `view_id`, or `None`."""
        ...

    async def list_deleted(
        self, *, scope: ContentFilter, page: PageRequest, q: str | None = None
    ) -> Page[View]:
        """List soft-deleted views in `scope`, one page in the order `page` asks.

        The sort keys are `deleted_at` and `name` (ignoring case); with none, the
        order is by id.
        """
        ...

    async def purge(self, view_id: uuid.UUID) -> None:
        """Hard-delete the view, live or soft-deleted; unknown is a no-op."""
        ...

    async def list_deleted_before(
        self, cutoff: datetime, *, limit: int
    ) -> builtins.list[View]:
        """List views soft-deleted before `cutoff`, oldest first (ties by id).

        System-level and unscoped: every owner, for the retention purge.
        """
        ...

    async def count_deleted_before(self, cutoff: datetime) -> int:
        """Return how many views were soft-deleted before `cutoff`, any owner."""
        ...
