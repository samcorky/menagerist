from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.modules.media.domain.media_history import MediaChange
    from app.shared_kernel.actor import Actor


class InMemoryItemHistory:
    """Keeps recorded changes in a list, for tests."""

    def __init__(self) -> None:
        self.recorded: list[tuple[MediaChange, Actor]] = []

    async def record(self, change: MediaChange, actor: Actor) -> None:
        """Remember the change."""
        self.recorded.append((change, actor))
