"""Who a queued run acts as."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid

    from app.shared_kernel.actor import Actor


class RunActors(Protocol):
    """The owner's account as it is now."""

    async def actor_for(
        self, owner_id: uuid.UUID, grants: frozenset[str] | None
    ) -> Actor | None:
        """Return the owner with their current role, capped by `grants`, or `None`."""
        ...
