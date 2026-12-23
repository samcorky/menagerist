"""The graph's port for undoing a change to a file, over the media use case."""

import uuid
from datetime import UTC, datetime

from app.entrypoints.api.shared.bridges.file_undo import MediaFileUndo
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
)
from app.modules.graph.domain.undo import SkipReason
from app.modules.media.application.undo_media_change import (
    Left,
    UndoMediaChangeCommand,
    UndoMediaOutcome,
)
from app.modules.media.domain.media_history import MediaAction
from app.shared_kernel.actor import SYSTEM_ACTOR


class _Recording:
    def __init__(self, outcome: UndoMediaOutcome) -> None:
        self.outcome = outcome
        self.commands: list[UndoMediaChangeCommand] = []

    async def handle(
        self, command: UndoMediaChangeCommand, actor: object
    ) -> UndoMediaOutcome:
        self.commands.append(command)
        return self.outcome


def _entry(items: tuple[uuid.UUID, ...], kind: HistoryKind) -> HistoryEntry:
    return HistoryEntry(
        id=uuid.uuid7(),
        owner_id=None,
        subject_kind=SubjectKind.MEDIA,
        subject_id=uuid.uuid7(),
        item_ids=items,
        kind=kind,
        actor_id=uuid.uuid7(),
        via_token=False,
        cause=ChangeCause.EDIT,
        run_id=None,
        changes={"filename": {"new": "a.jpg"}},
        at=datetime.now(UTC),
        undoes=None,
    )


async def test_an_entry_about_an_item_goes_to_the_media_use_case() -> None:
    """The outcome comes back in the graph's own terms."""
    item = uuid.uuid7()
    media = _Recording(
        UndoMediaOutcome(
            restored=("filename",), skipped=(("cover", Left.CHANGED_SINCE),)
        )
    )
    run = uuid.uuid7()
    entry = _entry((item,), HistoryKind.MEDIA_UPDATED)

    done = await MediaFileUndo(media).undo(entry, SYSTEM_ACTOR, run)  # type: ignore[arg-type]

    (command,) = media.commands
    assert (command.action, command.target_id, command.run_id) == (
        MediaAction.UPDATED,
        item,
        run,
    )
    assert done.restored == ("filename",)
    assert [(s.field, s.reason) for s in done.skipped] == [
        ("cover", SkipReason.CHANGED_SINCE)
    ]


async def test_a_connections_file_is_not_undoable() -> None:
    """The entry names both ends but not the connection, so it cannot be found."""
    media = _Recording(UndoMediaOutcome())
    entry = _entry((uuid.uuid7(), uuid.uuid7()), HistoryKind.MEDIA_ADDED)

    done = await MediaFileUndo(media).undo(entry, SYSTEM_ACTOR, None)  # type: ignore[arg-type]

    assert media.commands == []
    assert done.skipped[0].reason is SkipReason.NOT_UNDOABLE
