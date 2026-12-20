"""PostgreSQL storage for remembered entries."""

from typing import TYPE_CHECKING

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from app.modules.memory.adapters.persistence.models import MemoryEntryModel
from app.modules.memory.domain.memory import MemoryEntry

if TYPE_CHECKING:
    from collections.abc import Collection
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession


def _to_domain(model: MemoryEntryModel) -> MemoryEntry:
    return MemoryEntry(
        id=model.id,
        owner_id=model.owner_id,
        list_key=model.list_key,
        key=model.key,
        value=model.value,
        at=model.at,
        removed=model.removed,
    )


class SqlAlchemyMemoryRepository:
    """Rows in `memory_entries`, written as an upsert on owner, list and key."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def in_list(self, owner_id: UUID, list_key: str) -> list[MemoryEntry]:
        """Every entry of one list."""
        models = await self._session.scalars(
            select(MemoryEntryModel)
            .where(
                MemoryEntryModel.owner_id == owner_id,
                MemoryEntryModel.list_key == list_key,
            )
            .execution_options(populate_existing=True)
        )
        return [_to_domain(m) for m in models]

    async def list_all(self, owner_id: UUID) -> list[MemoryEntry]:
        """Every entry of every list of one person."""
        models = await self._session.scalars(
            select(MemoryEntryModel)
            .where(MemoryEntryModel.owner_id == owner_id)
            .execution_options(populate_existing=True)
        )
        return [_to_domain(m) for m in models]

    async def save(self, entry: MemoryEntry) -> None:
        """Insert the entry, or replace the one at its owner, list and key."""
        values = {
            "id": entry.id,
            "owner_id": entry.owner_id,
            "list_key": entry.list_key,
            "key": entry.key,
            "value": entry.value,
            "at": entry.at,
            "removed": entry.removed,
        }
        await self._session.execute(
            insert(MemoryEntryModel)
            .values(**values)
            .on_conflict_do_update(
                index_elements=["owner_id", "list_key", "key"],
                set_={k: values[k] for k in ("value", "at", "removed")},
            )
        )

    async def delete(
        self, owner_id: UUID, list_key: str, keys: Collection[str]
    ) -> None:
        """Drop these entries of one list."""
        await self._session.execute(
            delete(MemoryEntryModel).where(
                MemoryEntryModel.owner_id == owner_id,
                MemoryEntryModel.list_key == list_key,
                MemoryEntryModel.key.in_(list(keys)),
            )
        )
