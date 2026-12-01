from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid

    from app.modules.enrichment.domain.type_source import TypeSource
    from app.shared_kernel.content_filter import ContentFilter


class TypeSourceRepository(Protocol):
    """Access to the sources item types are enriched from, independent of storage."""

    async def replace_for_type(
        self, type_id: uuid.UUID, sources: list[TypeSource], *, owner_id: uuid.UUID
    ) -> None:
        """Make `sources` the whole list for `owner_id`'s type, an empty one clears it.

        Raises:
            ValidationError: If two sources name the same provider.
        """
        ...

    async def list_for_type(
        self, type_id: uuid.UUID, *, scope: ContentFilter
    ) -> list[TypeSource]:
        """Return a type's sources in the order the type lists them."""
        ...

    async def list_for_types(
        self, type_ids: list[uuid.UUID], *, scope: ContentFilter
    ) -> dict[uuid.UUID, list[TypeSource]]:
        """Return the sources of each type asked about; a type with none is absent."""
        ...

    async def list_all(self, *, scope: ContentFilter) -> list[TypeSource]:
        """Return every source of every type in `scope`, in listed order."""
        ...

    async def remove_for_type(
        self, type_id: uuid.UUID, *, scope: ContentFilter
    ) -> None:
        """Delete every source of a type, as when the type is deleted."""
        ...
