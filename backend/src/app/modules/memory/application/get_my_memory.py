"""Read everything the app remembers for the signed-in person."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.memory.domain.memory import newest_first
from app.modules.memory.ports.memory_repository import MemoryRepository
from app.shared_kernel.access import Access, OwnAccount
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.modules.memory.domain.memory import MemoryEntry
    from app.shared_kernel.actor import Actor


@dataclass(frozen=True, kw_only=True)
class GetMyMemoryQuery:
    """Memory takes no filter; the actor names the owner."""


class GetMyMemory(
    QueryHandler[MemoryRepository, GetMyMemoryQuery, dict[str, list["MemoryEntry"]]]
):
    """Each list that has entries, newest first, forgotten ones included."""

    access: ClassVar[Access] = OwnAccount()

    async def _handle(
        self, request: GetMyMemoryQuery, actor: Actor
    ) -> dict[str, list[MemoryEntry]]:
        lists: dict[str, list[MemoryEntry]] = {}
        for entry in await self._repos.list_all(actor.id):
            lists.setdefault(entry.list_key, []).append(entry)
        return {key: newest_first(entries) for key, entries in sorted(lists.items())}
