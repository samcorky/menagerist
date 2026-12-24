from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from app.modules.enrichment.domain.link_history import LinkChange
    from app.shared_kernel.actor import Actor


class LinkHistory(Protocol):
    """Records a change to an item's link to a source in that item's history.

    It is built over the same session as the change, so the entry commits or rolls
    back with it.
    """

    async def record(self, change: LinkChange, actor: Actor) -> None:
        """Add an entry for the change."""
        ...
