import unicodedata
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.shared_kernel.paging import page_rows, timestamp_value
from app.shared_kernel.text import matches_text

if TYPE_CHECKING:
    import builtins
    import uuid

    from app.modules.collections.domain.collection import Collection, CollectionKind
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest


def _fold(text: str) -> str:
    """Casefold `text` and strip combining accents.

    Close to Postgres `lower(unaccent(...))` but not equal: letters `unaccent`
    transliterates without a combining mark (Æ, Ø, Ł, Đ, Þ and others) differ.
    """
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


class InMemoryCollectionRepository:
    """Dict-backed `CollectionRepository` for tests."""

    def __init__(self) -> None:
        self._collections: dict[uuid.UUID, Collection] = {}
        # (user, collection) -> when it was favourited; the twin of
        # `collection_favourites`.
        self._favourites: dict[tuple[uuid.UUID, uuid.UUID], datetime] = {}

    async def add(self, collection: Collection) -> None:
        """Add a new collection."""
        self._collections[collection.id] = collection

    async def save(self, collection: Collection) -> None:
        """Persist changes to an existing collection, including soft deletion."""
        self._collections[collection.id] = collection

    def owner_of(self, collection_id: uuid.UUID) -> uuid.UUID | None:
        """Return the owner of the stored collection, deleted or not, or `None`."""
        found = self._collections.get(collection_id)
        return None if found is None else found.owner_id

    @staticmethod
    def _visible(collection: Collection, scope: ContentFilter) -> bool:
        """Whether `collection` is live and its owner is inside `scope`."""
        return not collection.is_deleted and scope.covers(collection.owner_id)

    async def get(
        self, collection_id: uuid.UUID, *, scope: ContentFilter
    ) -> Collection | None:
        """Return the live collection with `collection_id` in `scope`, or `None`."""
        found = self._collections.get(collection_id)
        if found is None or not self._visible(found, scope):
            return None
        return self._viewed(found, scope)

    def _viewed(self, collection: Collection, scope: ContentFilter) -> Collection:
        """Mark the stored collection with the viewer's own favourite and return it.

        The flag is set on the shared instance just before each read returns, which
        is enough for a test double where one read is used at a time.
        """
        collection.favourite = self._is_favourite(collection, scope)
        return collection

    def _is_favourite(self, collection: Collection, scope: ContentFilter) -> bool:
        """Whether the person `scope` stands for has favourited the collection."""
        return (
            scope.user_id is not None
            and (scope.user_id, collection.id) in self._favourites
        )

    async def set_favourite(
        self, collection_id: uuid.UUID, favourite: bool, *, scope: ContentFilter
    ) -> None:
        """Record or remove the scope's person's favourite on a live collection."""
        if scope.user_id is None:
            msg = "A favourite belongs to one person; the scope names none."
            raise ValueError(msg)
        found = self._collections.get(collection_id)
        if found is None or not self._visible(found, scope):
            return
        key = (scope.user_id, collection_id)
        if not favourite:
            self._favourites.pop(key, None)
        elif key not in self._favourites:
            self._favourites[key] = datetime.now(UTC)

    async def get_by_slug(
        self, slug: str, *, scope: ContentFilter
    ) -> Collection | None:
        """Return the live collection with `slug` in `scope`, or `None`."""
        found = next(
            (
                c
                for c in sorted(self._collections.values(), key=lambda c: c.id)
                if self._visible(c, scope) and c.slug.value == slug
            ),
            None,
        )
        return None if found is None else self._viewed(found, scope)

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
        needle = _fold((q or "").strip())
        live = [
            c
            for c in self._collections.values()
            if self._visible(self._viewed(c, scope), scope)
            and (kind is None or c.kind is kind)
            and (favourite is None or c.favourite is favourite)
            and (
                not needle
                or needle in _fold(c.name)
                or needle in _fold(c.description or "")
            )
        ]
        return page_rows(
            live,
            page,
            id_of=lambda c: c.id,
            values={
                "name": lambda c: c.name.lower(),
                "created_at": lambda c: timestamp_value(c.created_at),
                "updated_at": lambda c: timestamp_value(c.updated_at),
            },
        )

    def _deleted_rows(self, scope: ContentFilter) -> builtins.list[Collection]:
        """Soft-deleted collections in `scope`, newest deleted first (ties by id)."""
        return sorted(
            (
                c
                for c in self._collections.values()
                if c.deleted_at is not None and scope.covers(c.owner_id)
            ),
            key=lambda c: (c.deleted_at, c.id),
            reverse=True,
        )

    async def list_with_stored_queries(
        self, *, scope: ContentFilter
    ) -> builtins.list[Collection]:
        """List collections, deleted ones included, holding a definition or totals."""
        return [
            c
            for c in self._collections.values()
            if scope.covers(c.owner_id)
            and (c.definition is not None or c.summary is not None)
        ]

    async def get_deleted(
        self, collection_id: uuid.UUID, *, scope: ContentFilter
    ) -> Collection | None:
        """Return the soft-deleted collection with `collection_id`, or `None`."""
        return next(
            (c for c in self._deleted_rows(scope) if c.id == collection_id), None
        )

    async def list_deleted(
        self, *, scope: ContentFilter, page: PageRequest, q: str | None = None
    ) -> Page[Collection]:
        """List soft-deleted collections in `scope`, one page as `page` asks."""
        return page_rows(
            [c for c in self._deleted_rows(scope) if matches_text(q, c.name)],
            page,
            id_of=lambda c: c.id,
            values={
                "deleted_at": lambda c: (
                    timestamp_value(c.deleted_at) if c.deleted_at else None
                ),
                "name": lambda c: c.name.lower(),
            },
        )

    async def count_deleted(self, *, scope: ContentFilter) -> int:
        """Return the number of soft-deleted collections in `scope`."""
        return len(self._deleted_rows(scope))

    async def purge(self, collection_id: uuid.UUID) -> None:
        """Hard-delete the collection row, live or soft-deleted; unknown is a no-op."""
        self._collections.pop(collection_id, None)
        for key in [k for k in self._favourites if k[1] == collection_id]:
            del self._favourites[key]

    async def list_deleted_before(
        self, cutoff: datetime, *, limit: int
    ) -> builtins.list[Collection]:
        """List collections soft-deleted before `cutoff`, oldest first (ties by id)."""
        return self._before(cutoff)[:limit]

    async def count_deleted_before(self, cutoff: datetime) -> int:
        """Return how many collections were soft-deleted before `cutoff`, any owner."""
        return len(self._before(cutoff))

    def _before(self, cutoff: datetime) -> builtins.list[Collection]:
        """Rows soft-deleted before `cutoff`, oldest first (ties by id)."""
        return sorted(
            (
                row
                for row in self._collections.values()
                if row.deleted_at is not None and row.deleted_at < cutoff
            ),
            key=lambda row: (row.deleted_at, row.id),
        )

    async def claim_orphaned(
        self, owner_id: uuid.UUID, *, legacy_owner_ids: frozenset[uuid.UUID]
    ) -> int:
        """Give `owner_id` every collection with no owner or a legacy owner."""
        claimed = [
            row
            for row in self._collections.values()
            if row.owner_id is None or row.owner_id in legacy_owner_ids
        ]
        for row in claimed:
            row.owner_id = owner_id
        return len(claimed)
