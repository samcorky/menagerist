from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid

    from app.modules.graph.domain.history import HistoryEntry
    from app.modules.graph.domain.import_undo import KeptReason
    from app.shared_kernel.actor import Actor


class CollectionUndo(Protocol):
    """Takes back a collection an import made.

    Collections belong to another module, so the graph asks for it through this port.
    """

    async def undo_creation(
        self, entry: HistoryEntry, actor: Actor, run_id: uuid.UUID
    ) -> KeptReason | None:
        """Delete the collection, or say why it was kept; `None` when it is gone."""
        ...
