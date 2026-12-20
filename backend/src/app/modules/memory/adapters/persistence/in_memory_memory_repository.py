"""A dictionary-backed `MemoryRepository` for fast tests."""

from copy import copy
from typing import TYPE_CHECKING
from uuid import UUID

if TYPE_CHECKING:
    from collections.abc import Collection

    from app.modules.memory.domain.memory import MemoryEntry

type Address = tuple[UUID, str, str]


class InMemoryMemoryRepository:
    """Detached copies keyed by owner, list and key."""

    def __init__(self, rows: dict[Address, MemoryEntry] | None = None) -> None:
        self._rows = rows if rows is not None else {}

    async def in_list(self, owner_id: UUID, list_key: str) -> list[MemoryEntry]:
        """Copies of every entry of one list."""
        return [
            copy(row)
            for (owner, key, _), row in self._rows.items()
            if owner == owner_id and key == list_key
        ]

    async def list_all(self, owner_id: UUID) -> list[MemoryEntry]:
        """Copies of every entry of one person."""
        return [
            copy(row) for (owner, _, _), row in self._rows.items() if owner == owner_id
        ]

    async def save(self, entry: MemoryEntry) -> None:
        """Store a copy, replacing any entry at the same address."""
        self._rows[(entry.owner_id, entry.list_key, entry.key)] = copy(entry)

    async def delete(
        self, owner_id: UUID, list_key: str, keys: Collection[str]
    ) -> None:
        """Drop the entries."""
        for key in keys:
            self._rows.pop((owner_id, list_key, key), None)
