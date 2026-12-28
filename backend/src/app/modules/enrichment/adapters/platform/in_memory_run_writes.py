"""Run writes kept in memory, for tests."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid

    from app.shared_kernel.actor import Actor


class InMemoryRunWrites:
    """Counts the items each run wrote into, and forgets them when put back."""

    def __init__(self) -> None:
        self.written: dict[uuid.UUID, int] = {}
        self.put_back_by: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def put_back(self, run_id: uuid.UUID, actor: Actor) -> int:
        """Return how many items the run wrote into, once."""
        self.put_back_by.append((run_id, actor.id))
        return self.written.pop(run_id, 0)
