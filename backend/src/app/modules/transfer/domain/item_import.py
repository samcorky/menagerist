"""A file uploaded to import, a CSV or an exported bundle, and what became of it.

The file is stored once; inspecting and previewing read it by id, and running it
queues the import for the worker, which works through the queue one import at a
time, taking turns between people.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

from app.modules.transfer.domain.errors import InvalidImportStateError
from app.modules.transfer.domain.tabular import (
    ColumnMapping,
    ConnectionColumn,
    DayMonthOrder,
)
from app.shared_kernel.mixins import Identifiable, Owned, Timestamped
from app.shared_kernel.progress import ProgressSnapshot

if TYPE_CHECKING:
    from collections.abc import Sequence


MAX_FILENAME_LENGTH = 255
# How often an undo the worker was stopped in the middle of is started by itself.
MAX_UNDO_ATTEMPTS = 3
_UNDO_INTERRUPTED = (
    "The server stopped each time part-way. What was taken back so far stays so, and "
    + "undoing it again carries on from there."
)


class ImportStatus(StrEnum):
    """Where an uploaded file is in its life. The values are stored."""

    UPLOADED = "uploaded"
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    # Asked to be undone, being undone, and undone. An undo that fails goes back to how
    # the import ended.
    UNDO_QUEUED = "undo_queued"
    UNDOING = "undoing"
    UNDONE = "undone"


class ImportKind(StrEnum):
    """What an uploaded file is, which says how it is read. The values are stored."""

    CSV = "csv"
    # A zip of one CSV and the pictures and files its rows name.
    CSV_ZIP = "csv_zip"
    BUNDLE = "bundle"

    @property
    def is_table(self) -> bool:
        """Whether its rows are matched to an item type's fields."""
        return self is not ImportKind.BUNDLE


_BUNDLE_TYPES = frozenset(
    {"application/zip", "application/x-zip-compressed", "application/json"}
)


def import_kind(content_type: str | None) -> ImportKind:
    """What an upload says it is; anything but a zip or JSON is read as a CSV."""
    media_type = (content_type or "").partition(";")[0].strip().lower()
    return ImportKind.BUNDLE if media_type in _BUNDLE_TYPES else ImportKind.CSV


_FINISHED = (ImportStatus.SUCCEEDED, ImportStatus.FAILED)
_BEFORE_THE_END = (ImportStatus.UPLOADED, ImportStatus.QUEUED, ImportStatus.RUNNING)
# What waits for the worker, and what it is doing now.
WAITING = (ImportStatus.QUEUED, ImportStatus.UNDO_QUEUED)
WORKING = (ImportStatus.RUNNING, ImportStatus.UNDOING)


@dataclass(frozen=True, kw_only=True)
class ImportOptions:
    """How to import the file: everything a run needs besides the file itself."""

    item_type: str
    mapping: tuple[ColumnMapping, ...] = ()
    list_separator: str = ","
    day_month_order: DayMonthOrder = DayMonthOrder.DAY_FIRST
    key_field: str | None = None
    restore: tuple[str, ...] = ()
    connections: tuple[ConnectionColumn, ...] = ()
    whole_source: bool = False
    delete_missing: tuple[str, ...] = ()
    leave_out: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class RefusedFile:
    """A picture or file that was left out, and why."""

    filename: str
    reason: str


# How many refused files are named; the count says how many there were.
MAX_REFUSED_LISTED = 50


@dataclass(frozen=True, kw_only=True)
class ImportOutcome:
    """What a finished import added and brought up to date."""

    items_added: int
    connections_added: int
    items_updated: int = 0
    items_deleted: int = 0
    files_added: int = 0
    files_refused: int = 0
    refused: tuple[RefusedFile, ...] = ()


class KeptKind(StrEnum):
    """What an undo left in place is. The values are stored."""

    ITEM = "item"
    CONNECTION = "connection"
    FILE = "file"
    ITEM_TYPE = "item_type"
    RELATIONSHIP_TYPE = "relationship_type"
    COLLECTION = "collection"


class KeptBecause(StrEnum):
    """Why undoing an import left something in place. The values are stored."""

    EDITED = "edited"
    IN_USE = "in_use"
    # A type that things in Recently deleted need, to be restored.
    NEEDED = "needed"
    NOT_ALLOWED = "not_allowed"


@dataclass(frozen=True, kw_only=True)
class KeptEntry:
    """One thing an undo left in place."""

    kind: KeptKind
    id: uuid.UUID
    label: str
    reason: KeptBecause


# How many kept things are named; the count says how many there were.
MAX_KEPT_LISTED = 50


@dataclass(frozen=True, kw_only=True)
class UndoOutcome:
    """What undoing an import took back, and what it left."""

    items_removed: int = 0
    items_reverted: int = 0
    items_restored: int = 0
    connections_removed: int = 0
    files_removed: int = 0
    types_removed: int = 0
    collections_removed: int = 0
    kept_count: int = 0
    kept: tuple[KeptEntry, ...] = ()


@dataclass(kw_only=True, eq=False)
class ItemImport(Identifiable, Owned, Timestamped):
    """One uploaded file and its import.

    `grants` is the permission ceiling of the token that queued it (`None` for a
    session), so the worker runs it with no more than the person asked with.
    """

    filename: str
    size: int
    status: ImportStatus
    expires_at: datetime
    kind: ImportKind = ImportKind.CSV
    # How to read a CSV; a bundle says that itself.
    options: ImportOptions | None = None
    grants: frozenset[str] | None = None
    progress: ProgressSnapshot | None = None
    outcome: ImportOutcome | None = None
    failure: str | None = None
    queued_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    # Whether it did anything an undo could take back.
    undoable: bool = False
    undo: UndoOutcome | None = None
    undo_failure: str | None = None
    # How often the worker has started the undo that was last asked for.
    undo_attempts: int = 0
    undone_at: datetime | None = None

    @classmethod
    def upload(
        cls,
        *,
        owner_id: uuid.UUID,
        filename: str,
        size: int,
        now: datetime,
        keep_for: timedelta,
        kind: ImportKind = ImportKind.CSV,
    ) -> ItemImport:
        """Record a file `owner_id` just stored, kept until `keep_for` from `now`."""
        return cls(
            id=uuid.uuid7(),
            owner_id=owner_id,
            filename=filename.strip()[:MAX_FILENAME_LENGTH] or "import.csv",
            size=size,
            status=ImportStatus.UPLOADED,
            kind=kind,
            expires_at=now + keep_for,
            created_at=now,
            updated_at=now,
        )

    @property
    def is_finished(self) -> bool:
        """Whether the import has run, whichever way it ended or undone since."""
        return self.status not in _BEFORE_THE_END

    @property
    def is_busy(self) -> bool:
        """Whether it waits for the worker, or the worker has it now."""
        return self.status in WAITING or self.status in WORKING

    @property
    def can_undo(self) -> bool:
        """Whether an undo can be asked for."""
        return self.undoable and self.status in _FINISHED

    def queue(
        self,
        options: ImportOptions | None,
        grants: frozenset[str] | None,
        now: datetime,
    ) -> None:
        """Ask for the file to be imported, a CSV with `options`.

        Raises:
            InvalidImportStateError: it is already queued, running or finished.
        """
        self._require(ImportStatus.UPLOADED)
        self.options = options
        self.grants = grants
        self.status = ImportStatus.QUEUED
        self.queued_at = now
        self.updated_at = now

    def queue_undo(self, grants: frozenset[str] | None, now: datetime) -> None:
        """Ask for what the import did to be taken back.

        Raises:
            InvalidImportStateError: it has not run, or did nothing to undo.
        """
        self._require(*_FINISHED)
        if not self.undoable:
            raise InvalidImportStateError("This import did nothing that can be undone.")
        self.grants = grants
        self.status = ImportStatus.UNDO_QUEUED
        self.undo_failure = None
        self.undo_attempts = 0
        self.progress = None
        self.queued_at = now
        self.updated_at = now

    def start(self, now: datetime) -> None:
        """The worker took the import, or its undo."""
        self._require(*WAITING)
        self.status = (
            ImportStatus.RUNNING
            if self.status is ImportStatus.QUEUED
            else ImportStatus.UNDOING
        )
        self.undo_attempts += self.status is ImportStatus.UNDOING
        self.started_at = now
        self.updated_at = now

    def report(self, snapshot: ProgressSnapshot, now: datetime) -> None:
        """Keep how far the running import has got."""
        if self.status not in WORKING:
            return  # a late write after the import ended changes nothing
        self.progress = snapshot
        self.updated_at = now

    def succeed(
        self, outcome: ImportOutcome, now: datetime, keep_for: timedelta
    ) -> None:
        """The import finished; its record is kept for `keep_for`, to be undone."""
        self._require(ImportStatus.RUNNING)
        self.status = ImportStatus.SUCCEEDED
        self.outcome = outcome
        self.finished_at = now
        self.expires_at = now + keep_for
        self.updated_at = now

    def fail(self, reason: str, now: datetime, keep_for: timedelta) -> None:
        """The import could not finish, or could not start; `reason` says why.

        Its record is kept for `keep_for`, as it may have added something to undo.
        """
        self._require(ImportStatus.QUEUED, ImportStatus.RUNNING)
        self.status = ImportStatus.FAILED
        self.failure = reason
        self.finished_at = now
        self.expires_at = now + keep_for
        self.updated_at = now

    def undone(self, outcome: UndoOutcome, now: datetime, keep_for: timedelta) -> None:
        """The undo finished; what it took back can be read for `keep_for`."""
        self._require(ImportStatus.UNDOING)
        self.status = ImportStatus.UNDONE
        self.undo = outcome
        self.undone_at = now
        self.expires_at = now + keep_for
        self.updated_at = now

    def undo_failed(self, reason: str, now: datetime, keep_for: timedelta) -> None:
        """The undo could not finish; it can be asked for again for `keep_for`."""
        self._require(ImportStatus.UNDOING)
        self.status = (
            ImportStatus.FAILED if self.outcome is None else ImportStatus.SUCCEEDED
        )
        self.undo_failure = reason
        self.expires_at = now + keep_for
        self.updated_at = now

    def resume_undo(self, now: datetime, keep_for: timedelta) -> None:
        """The worker stopped part-way through the undo, which is safe to repeat.

        Not for ever: an undo that itself stops the worker would hold up everyone's.
        """
        if self.undo_attempts >= MAX_UNDO_ATTEMPTS:
            self.undo_failed(_UNDO_INTERRUPTED, now, keep_for)
            return
        self._require(ImportStatus.UNDOING)
        self.status = ImportStatus.UNDO_QUEUED
        self.updated_at = now

    def _require(self, *allowed: ImportStatus) -> None:
        if self.status not in allowed:
            raise InvalidImportStateError(
                f"This import is {self.status.replace('_', ' ')}, so it cannot do that."
            )


def turn_order(
    waiting: Sequence[ItemImport], served: Sequence[uuid.UUID]
) -> list[ItemImport]:
    """Put the waiting imports in the order the worker will run them.

    The worker runs `[0]` next, and each waiting import's place in the list is how
    many run before it, so both must agree. People take turns: one person's five
    files must not hold back everyone else's one. Each person's own imports keep
    the order they were queued in.

    Args:
        waiting: Every queued import, oldest first.
        served: The owners of the imports started most recently, newest first.

    Returns:
        The same imports, the next to run first.
    """
    queues: dict[uuid.UUID | None, list[ItemImport]] = {}
    for item in waiting:
        queues.setdefault(item.owner_id, []).append(item)
    since: dict[uuid.UUID | None, int] = {}
    for turns_ago, owner in enumerate(served):
        since.setdefault(owner, turns_ago)
    # Longest since their last turn goes first; nobody recent beats everyone, and
    # ties keep the order of each person's oldest waiting import (a stable sort).
    owners = sorted(queues, key=lambda owner: -since.get(owner, len(served)))
    rounds = max((len(q) for q in queues.values()), default=0)
    return [
        queues[owner][turn]
        for turn in range(rounds)
        for owner in owners
        if turn < len(queues[owner])
    ]
