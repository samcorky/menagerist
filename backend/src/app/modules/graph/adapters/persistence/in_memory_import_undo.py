"""In-memory twins of the ports that undoing an import asks other modules through."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection

    from app.modules.graph.domain.history import HistoryEntry
    from app.modules.graph.domain.import_undo import KeptReason
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter


class InMemoryItemUse:
    """Holds which items are on collections, and the files on each thing."""

    def __init__(self) -> None:
        self.on_collections: set[uuid.UUID] = set()
        self.attached: set[tuple[uuid.UUID, uuid.UUID]] = set()

    async def collected(self, *, scope: ContentFilter) -> set[uuid.UUID]:
        """Every item said to be on a collection."""
        return set(self.on_collections)

    async def files(
        self,
        target_ids: Collection[uuid.UUID],
        *,
        scope: ContentFilter,
        on_connections: bool = False,
    ) -> set[tuple[uuid.UUID, uuid.UUID]]:
        """The files said to be on the targets."""
        return {pair for pair in self.attached if pair[0] in target_ids}


class InMemoryCollectionUndo:
    """Takes back every collection but those it is told to keep."""

    def __init__(self) -> None:
        self.keep: dict[uuid.UUID, KeptReason] = {}
        self.removed: list[uuid.UUID] = []

    async def undo_creation(
        self, entry: HistoryEntry, actor: Actor, run_id: uuid.UUID
    ) -> KeptReason | None:
        """Keep it if told to, or remember it as removed."""
        reason = self.keep.get(entry.subject_id)
        if reason is None:
            self.removed.append(entry.subject_id)
        return reason
