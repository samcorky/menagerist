from typing import TYPE_CHECKING

from app.shared_kernel.errors import ConflictError
from app.shared_kernel.paging import page_rows, timestamp_value
from app.shared_kernel.text import matches_text

if TYPE_CHECKING:
    import builtins
    import uuid

    from app.modules.transfer.domain.saved_mapping import SavedMapping
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest


class InMemorySavedMappingRepository:
    """Dict-backed `SavedMappingRepository` for tests."""

    def __init__(self) -> None:
        self.mappings: dict[uuid.UUID, SavedMapping] = {}

    async def add(self, mapping: SavedMapping) -> None:
        """Add a new mapping; `ConflictError` if the name is taken for the type."""
        self._write(mapping)

    async def save(self, mapping: SavedMapping) -> None:
        """Persist changes; `ConflictError` if the name is taken for the type."""
        self._write(mapping)

    def _write(self, mapping: SavedMapping) -> None:
        # `lower`, as the database's unique index has it.
        same = (mapping.owner_id, mapping.item_type, mapping.name.lower())
        if any(
            other.id != mapping.id
            and (other.owner_id, other.item_type, other.name.lower()) == same
            for other in self.mappings.values()
        ):
            raise ConflictError(
                f"You already have a mapping called '{mapping.name}' for this item "
                + "type."
            )
        self.mappings[mapping.id] = mapping

    async def delete(self, mapping_id: uuid.UUID) -> None:
        """Remove a mapping; nothing happens if there is none."""
        self.mappings.pop(mapping_id, None)

    async def get(
        self, mapping_id: uuid.UUID, *, scope: ContentFilter
    ) -> SavedMapping | None:
        """Return the mapping with `mapping_id` within `scope`, or `None`."""
        found = self.mappings.get(mapping_id)
        return found if found is not None and scope.covers(found.owner_id) else None

    async def every(
        self, *, scope: ContentFilter, item_type: str | None = None
    ) -> builtins.list[SavedMapping]:
        """Every mapping in `scope`, or only `item_type`'s, by id."""
        return [
            m
            for m in sorted(self.mappings.values(), key=lambda m: m.id)
            if scope.covers(m.owner_id)
            and (item_type is None or m.item_type == item_type)
        ]

    async def list(
        self,
        *,
        scope: ContentFilter,
        page: PageRequest,
        q: str | None = None,
        item_type: str | None = None,
    ) -> Page[SavedMapping]:
        """Return one page of the mappings in `scope`, in the order `page` asks."""
        return page_rows(
            [
                m
                for m in sorted(self.mappings.values(), key=lambda m: m.id)
                if scope.covers(m.owner_id)
                and (item_type is None or m.item_type == item_type)
                and matches_text(q, close=(m.name,))
            ],
            page,
            id_of=lambda m: m.id,
            values={
                "name": lambda m: m.name.lower(),
                "created_at": lambda m: timestamp_value(m.created_at),
                "updated_at": lambda m: timestamp_value(m.updated_at),
            },
        )
