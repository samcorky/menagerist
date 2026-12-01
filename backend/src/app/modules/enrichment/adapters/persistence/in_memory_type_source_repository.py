from typing import TYPE_CHECKING

from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    import uuid

    from app.modules.enrichment.domain.type_source import TypeSource
    from app.shared_kernel.content_filter import ContentFilter


class InMemoryTypeSourceRepository:
    """Dict-backed `TypeSourceRepository` for tests."""

    def __init__(self) -> None:
        self._sources: dict[uuid.UUID, TypeSource] = {}

    async def replace_for_type(
        self, type_id: uuid.UUID, sources: list[TypeSource], *, owner_id: uuid.UUID
    ) -> None:
        """Make `sources` the whole list for `owner_id`'s type."""
        if len({source.provider for source in sources}) != len(sources):
            raise ValidationError("a type has one source for each provider")
        self._sources = {
            key: source
            for key, source in self._sources.items()
            if (source.type_id, source.owner_id) != (type_id, owner_id)
        }
        for source in sources:
            self._sources[source.id] = source

    async def list_for_type(
        self, type_id: uuid.UUID, *, scope: ContentFilter
    ) -> list[TypeSource]:
        """Return a type's sources in the order the type lists them."""
        found = (
            source
            for source in self._sources.values()
            if source.type_id == type_id and scope.covers(source.owner_id)
        )
        return sorted(found, key=lambda source: (source.position, source.provider))

    async def list_for_types(
        self, type_ids: list[uuid.UUID], *, scope: ContentFilter
    ) -> dict[uuid.UUID, list[TypeSource]]:
        """Return the sources of each type asked about."""
        found: dict[uuid.UUID, list[TypeSource]] = {}
        for type_id in type_ids:
            sources = await self.list_for_type(type_id, scope=scope)
            if sources:
                found[type_id] = sources
        return found

    async def list_all(self, *, scope: ContentFilter) -> list[TypeSource]:
        """Return every source of every type in `scope`, in listed order."""
        found = (
            source for source in self._sources.values() if scope.covers(source.owner_id)
        )
        return sorted(found, key=lambda source: (source.position, source.provider))

    async def remove_for_type(
        self, type_id: uuid.UUID, *, scope: ContentFilter
    ) -> None:
        """Delete every source of a type."""
        self._sources = {
            key: source
            for key, source in self._sources.items()
            if not (source.type_id == type_id and scope.covers(source.owner_id))
        }
