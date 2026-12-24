from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.modules.enrichment.domain.link_history import LinkChange
    from app.shared_kernel.actor import Actor


class InMemoryLinkHistory:
    """Keeps recorded changes in a list, for tests."""

    def __init__(self) -> None:
        self.recorded: list[tuple[LinkChange, Actor]] = []

    async def record(self, change: LinkChange, actor: Actor) -> None:
        """Remember the change."""
        self.recorded.append((change, actor))
