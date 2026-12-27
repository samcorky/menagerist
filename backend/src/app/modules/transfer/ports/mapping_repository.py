from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import builtins
    import uuid

    from app.modules.transfer.domain.saved_mapping import SavedMapping
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest


class SavedMappingRepository(Protocol):
    """People's saved column mappings, independent of storage backend."""

    async def add(self, mapping: SavedMapping) -> None:
        """Add a new mapping.

        Raises:
            ConflictError: If the owner has a mapping of that name for the type,
                ignoring case.
        """
        ...

    async def save(self, mapping: SavedMapping) -> None:
        """Persist changes to an existing mapping.

        Raises:
            ConflictError: If another mapping of the owner for the type has the name.
        """
        ...

    async def delete(self, mapping_id: uuid.UUID) -> None:
        """Remove a mapping; nothing happens if there is none."""
        ...

    async def get(
        self, mapping_id: uuid.UUID, *, scope: ContentFilter
    ) -> SavedMapping | None:
        """Return the mapping with `mapping_id` within `scope`, or `None`."""
        ...

    async def every(
        self, *, scope: ContentFilter, item_type: str | None = None
    ) -> builtins.list[SavedMapping]:
        """Every mapping in `scope`, or only `item_type`'s, by id."""
        ...

    async def list(
        self,
        *,
        scope: ContentFilter,
        page: PageRequest,
        q: str | None = None,
        item_type: str | None = None,
    ) -> Page[SavedMapping]:
        """Return one page of the mappings in `scope`, in the order `page` asks.

        The sort keys are `name` (ignoring case), `created_at` and `updated_at`; with
        none, the order is by id. A non-blank `q` keeps mappings whose name contains
        it, ignoring case and accents. An `item_type` keeps only that type's.
        """
        ...
