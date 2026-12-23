from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from app.modules.media.domain.media_history import MediaChange
    from app.shared_kernel.actor import Actor


class ItemHistory(Protocol):
    """Records a change to a file on an item in that item's history.

    It is built over the same session as the change, so the entry commits or rolls
    back with it.
    """

    async def record(self, change: MediaChange, actor: Actor) -> None:
        """Add an entry for the change; a target that no longer exists is skipped."""
        ...
