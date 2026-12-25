"""An uploaded import file and the steps of its life."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.transfer.domain.errors import InvalidImportStateError
from app.modules.transfer.domain.item_import import (
    MAX_FILENAME_LENGTH,
    MAX_UNDO_ATTEMPTS,
    ImportOptions,
    ImportOutcome,
    ImportStatus,
    ItemImport,
    UndoOutcome,
    turn_order,
)
from app.shared_kernel.progress import ProgressSnapshot

OWNER = uuid.UUID(int=0xA1)
BOB = uuid.UUID(int=0xB2)
CAROL = uuid.UUID(int=0xC3)
NOW = datetime(2026, 11, 24, 12, tzinfo=UTC)
OPTIONS = ImportOptions(item_type="autograph")
KEEP = timedelta(days=30)
LATER = NOW + timedelta(days=29)
SNAPSHOT = ProgressSnapshot(phases=(), message=None, percent=40, outcome="running")


def _uploaded(filename: str = "signed.csv") -> ItemImport:
    return ItemImport.upload(
        owner_id=OWNER,
        filename=filename,
        size=1204,
        now=NOW,
        keep_for=timedelta(hours=24),
    )


def _running() -> ItemImport:
    item = _uploaded()
    item.queue(OPTIONS, None, NOW)
    item.start(NOW)
    return item


def test_an_upload_waits_for_options_until_it_expires() -> None:
    """A new file is the owner's, uploaded, and kept for the given time."""
    item = _uploaded()
    assert item.owner_id == OWNER
    assert item.status is ImportStatus.UPLOADED
    assert item.expires_at == NOW + timedelta(hours=24)
    assert (item.created_at, item.updated_at) == (NOW, NOW)
    assert not item.is_finished


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("  signed.csv ", "signed.csv"),
        ("   ", "import.csv"),
        ("a" * 300, "a" * MAX_FILENAME_LENGTH),
    ],
)
def test_the_filename_is_tidied(given: str, kept: str) -> None:
    """Spacing goes, a blank name gets one, and a long one is cut."""
    assert _uploaded(given).filename == kept


def test_queueing_keeps_the_options_and_the_token_ceiling() -> None:
    """The worker later runs it with exactly these options and grants."""
    item = _uploaded()
    later = NOW + timedelta(minutes=2)
    item.queue(OPTIONS, frozenset({"transfer:bundle:import"}), later)
    assert item.status is ImportStatus.QUEUED
    assert item.options == OPTIONS
    assert item.grants == frozenset({"transfer:bundle:import"})
    assert item.queued_at == later


def test_a_queued_import_cannot_be_queued_again() -> None:
    """Running the same file twice would add its rows twice."""
    item = _uploaded()
    item.queue(OPTIONS, None, NOW)
    with pytest.raises(InvalidImportStateError, match="queued"):
        item.queue(OPTIONS, None, NOW)


def test_a_run_reports_progress_and_succeeds() -> None:
    """Progress is kept while running, then the outcome once finished."""
    item = _running()
    item.report(SNAPSHOT, NOW)
    item.succeed(ImportOutcome(items_added=3, connections_added=1), NOW, KEEP)
    assert item.status is ImportStatus.SUCCEEDED
    assert item.progress == SNAPSHOT
    assert item.outcome == ImportOutcome(items_added=3, connections_added=1)
    assert item.finished_at == NOW
    assert item.expires_at == NOW + KEEP
    assert item.is_finished


def test_progress_after_the_end_is_ignored() -> None:
    """A reporter's last write may land after the import ended."""
    item = _running()
    item.fail("The worker stopped.", NOW, KEEP)
    item.report(SNAPSHOT, NOW)
    assert item.progress is None
    assert item.failure == "The worker stopped."


def test_a_queued_import_can_fail_before_it_starts() -> None:
    """Its owner may be disabled by the time its turn comes."""
    item = _uploaded()
    item.queue(OPTIONS, None, NOW)
    item.fail("The account is disabled.", NOW, KEEP)
    assert item.status is ImportStatus.FAILED


def test_an_upload_cannot_skip_the_queue() -> None:
    """Only a queued import starts, and only a started one ends."""
    item = _uploaded()
    with pytest.raises(InvalidImportStateError):
        item.start(NOW)
    with pytest.raises(InvalidImportStateError):
        item.succeed(ImportOutcome(items_added=0, connections_added=0), NOW, KEEP)
    with pytest.raises(InvalidImportStateError):
        item.fail("no", NOW, KEEP)


def _files(*owners: uuid.UUID) -> list[ItemImport]:
    files = []
    for owner in owners:
        item = _uploaded()
        item.owner_id = owner
        files.append(item)
    return files


def test_people_take_turns_and_keep_their_own_order() -> None:
    """Five files from one person do not hold back another's one."""
    a1, a2, a3, b1, a4 = _files(OWNER, OWNER, OWNER, BOB, OWNER)
    assert turn_order([a1, a2, a3, b1, a4], []) == [a1, b1, a2, a3, a4]


def test_whoever_waited_longest_since_their_turn_goes_first() -> None:
    """Someone just served waits for those who were not; never served beats all."""
    a1, b1, c1 = _files(OWNER, BOB, CAROL)
    assert turn_order([a1, b1, c1], [OWNER, BOB, OWNER]) == [c1, b1, a1]
    assert turn_order([a1, b1, c1], [BOB, OWNER]) == [c1, a1, b1]


def test_nobody_waiting_is_an_empty_order() -> None:
    """The drain stops when there is nothing left."""
    assert turn_order([], [OWNER]) == []


def _finished(*, failed: bool = False, undoable: bool = True) -> ItemImport:
    item = _running()
    if failed:
        item.fail("It stopped.", NOW, KEEP)
    else:
        item.succeed(ImportOutcome(items_added=1, connections_added=0), NOW, KEEP)
    item.undoable = undoable
    return item


@pytest.mark.parametrize("failed", [False, True])
def test_a_finished_import_is_undone_through_the_queue(failed: bool) -> None:
    """One that failed part-way can be undone too, and only once."""
    item = _finished(failed=failed)
    assert item.can_undo
    item.queue_undo(frozenset({"x"}), NOW)
    assert item.status is ImportStatus.UNDO_QUEUED
    assert (item.grants, item.is_busy, item.can_undo) == (frozenset({"x"}), True, False)
    item.start(NOW)
    item.report(SNAPSHOT, NOW)
    assert item.progress == SNAPSHOT
    item.undone(UndoOutcome(items_removed=1), LATER, KEEP)
    assert (item.undo, item.undone_at) == (UndoOutcome(items_removed=1), LATER)
    assert item.expires_at == LATER + KEEP
    assert item.is_finished
    assert not item.is_busy
    with pytest.raises(InvalidImportStateError, match="undone"):
        item.queue_undo(None, NOW)


@pytest.mark.parametrize("failed", [False, True])
def test_a_failed_undo_can_be_asked_for_again(failed: bool) -> None:
    """The import reads as it did, with why the undo failed."""
    item = _finished(failed=failed)
    before = item.status
    item.queue_undo(None, NOW)
    item.start(NOW)
    item.undo_failed("It broke.", LATER, KEEP)
    assert item.expires_at == LATER + KEEP
    assert (item.status, item.undo_failure) == (before, "It broke.")
    item.queue_undo(None, NOW)
    assert item.undo_failure is None


def test_an_interrupted_undo_waits_for_its_turn_again() -> None:
    """Repeating it is safe, so nobody has to ask."""
    item = _finished()
    item.queue_undo(None, NOW)
    for _ in range(MAX_UNDO_ATTEMPTS):
        item.start(NOW)
        assert item.undo_failure is None
        item.resume_undo(NOW, KEEP)
    # One that stops the worker each time must not hold up everyone else for ever.
    assert item.status == "succeeded"
    assert item.undo_failure is not None
    item.queue_undo(None, NOW)
    assert item.undo_attempts == 0


def test_an_import_that_did_nothing_cannot_be_undone() -> None:
    """Nor can one that has not run."""
    item = _finished(undoable=False)
    assert not item.can_undo
    with pytest.raises(InvalidImportStateError, match="did nothing"):
        item.queue_undo(None, NOW)
    with pytest.raises(InvalidImportStateError, match="uploaded"):
        _uploaded().queue_undo(None, NOW)
