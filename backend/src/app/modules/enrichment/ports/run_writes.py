"""What an enrich run wrote into items, to be put back."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid

    from app.shared_kernel.actor import Actor


class RunWrites(Protocol):
    """The items' own history of what a run wrote, under the run's id."""

    async def put_back(self, run_id: uuid.UUID, actor: Actor) -> int:
        """Put back each item the run wrote into, bar values changed since.

        Returns how many items were put back.
        """
        ...
