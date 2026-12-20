"""Storage for remembered lists."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Collection
    from uuid import UUID

    from app.modules.memory.domain.memory import MemoryEntry


class MemoryRepository(Protocol):
    """Entries, one per person, list and key."""

    async def in_list(self, owner_id: UUID, list_key: str) -> list[MemoryEntry]:
        """Every entry of one list, in no particular order."""
        ...

    async def list_all(self, owner_id: UUID) -> list[MemoryEntry]:
        """Every entry of every list of one person."""
        ...

    async def save(self, entry: MemoryEntry) -> None:
        """Insert the entry, or replace the one at its owner, list and key."""
        ...

    async def delete(
        self, owner_id: UUID, list_key: str, keys: Collection[str]
    ) -> None:
        """Drop these entries of one list."""
        ...
