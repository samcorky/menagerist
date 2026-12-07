from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.shared_kernel.access import Access, System
from app.shared_kernel.access_guard import AccessGuard  # noqa: TC001
from app.shared_kernel.cqrs import UseCase
from app.shared_kernel.short_lived_store import ShortLivedStore  # noqa: TC001

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class SweepShortLivedEntriesCommand:
    """Request to remove what has expired from the short-lived store."""


class SweepShortLivedEntries(UseCase[SweepShortLivedEntriesCommand, int]):
    """Empty the short-lived store of every entry past its time.

    Reads already ignore an expired entry, so nothing wrong is ever served; this only
    keeps the table small when the server is idle, since a write is what sweeps
    otherwise. The scheduled job runs it, with no person behind it.
    """

    access: ClassVar[Access] = System()

    def __init__(self, guard: AccessGuard, store: ShortLivedStore) -> None:
        """Initialise with the access guard and the store."""
        self._guard = guard
        self._store = store

    async def _handle(
        self, request: SweepShortLivedEntriesCommand, actor: Actor
    ) -> int:
        """Remove the expired entries and say how many there were."""
        return await self._store.sweep()
