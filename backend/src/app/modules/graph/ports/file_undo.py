from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid

    from app.modules.graph.domain.history import HistoryEntry
    from app.modules.graph.domain.undo import FileUndone
    from app.shared_kernel.actor import Actor


class FileUndo(Protocol):
    """Puts back a change to a picture or file on an item.

    Files belong to another module, so the graph asks for it through this port.
    """

    async def undo(
        self, entry: HistoryEntry, actor: Actor, run_id: uuid.UUID | None
    ) -> FileUndone:
        """Undo the entry, as a new change that names it."""
        ...
