"""The graph module's way of putting back a change to a file on an item."""

from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.modules.graph.domain.history import HistoryKind
from app.modules.graph.domain.undo import FileUndone, Skipped, SkipReason
from app.modules.media.adapters.api.dependencies import get_undo_media_change_use_case
from app.modules.media.application.undo_media_change import (
    UndoMediaChange,
    UndoMediaChangeCommand,
)
from app.modules.media.domain.media_attachment import AttachmentTarget
from app.modules.media.domain.media_history import MediaAction

if TYPE_CHECKING:
    import uuid

    from app.modules.graph.domain.history import HistoryEntry
    from app.shared_kernel.actor import Actor

_ACTIONS = {
    HistoryKind.MEDIA_ADDED: MediaAction.ADDED,
    HistoryKind.MEDIA_REMOVED: MediaAction.REMOVED,
    HistoryKind.MEDIA_UPDATED: MediaAction.UPDATED,
}


class MediaFileUndo:
    """Undoes an entry about a file through the media module's own use case."""

    def __init__(self, undo: UndoMediaChange) -> None:
        self._undo = undo

    async def undo(
        self, entry: HistoryEntry, actor: Actor, run_id: uuid.UUID | None
    ) -> FileUndone:
        """Put the change back on the item or connection the file was attached to."""
        # Older entries did not say what the file was attached to.
        if entry.target_id is None:
            return FileUndone(
                skipped=(Skipped(field="file", reason=SkipReason.NOT_UNDOABLE),)
            )
        target = (
            AttachmentTarget.NODE if len(entry.item_ids) == 1 else AttachmentTarget.EDGE
        )
        outcome = await self._undo.handle(
            UndoMediaChangeCommand(
                entry_id=entry.id,
                action=_ACTIONS[entry.kind],
                asset_id=entry.subject_id,
                target_type=target,
                target_id=entry.target_id,
                changes=entry.changes,
                run_id=run_id,
            ),
            actor,
        )
        return FileUndone(
            reversed=outcome.reversed,
            restored=outcome.restored,
            skipped=tuple(
                Skipped(field=name, reason=SkipReason(reason.value))
                for name, reason in outcome.skipped
            ),
        )


def get_file_undo(
    undo: Annotated[UndoMediaChange, Depends(get_undo_media_change_use_case)],
) -> MediaFileUndo:
    """The file undo for a request."""
    return MediaFileUndo(undo)
