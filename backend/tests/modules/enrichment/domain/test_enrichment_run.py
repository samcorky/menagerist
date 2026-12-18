"""A run in the enrichment queue: its items, what became of them, and its states."""

import uuid
from datetime import UTC, datetime

import pytest

from app.modules.enrichment.domain.enrichment_run import (
    MAX_RUN_ITEMS,
    EnrichmentRun,
    EnrichmentRunStatus,
    ItemResult,
    MadeLink,
    RunKind,
)
from app.modules.enrichment.domain.errors import InvalidRunStateError
from app.shared_kernel.errors import ValidationError

NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)
OWNER = uuid.uuid4()
A, B, C = (uuid.uuid4() for _ in range(3))
LINK = MadeLink(link_id=uuid.uuid4(), provider="books", external_id="A1", title="A")


def run(*items: uuid.UUID) -> EnrichmentRun:
    """A new link run over `items`."""
    return EnrichmentRun.create(OWNER, RunKind.LINK, items or (A, B), grants=None)


def started(*items: uuid.UUID) -> EnrichmentRun:
    """A run under way."""
    made = run(*items)
    made.start(NOW)
    return made


def test_a_new_run_waits_with_each_item_once_in_order() -> None:
    """Repeats are dropped."""
    made = run(A, B, A)

    assert (made.status, made.item_ids, made.next_item) == (
        EnrichmentRunStatus.QUEUED,
        (A, B),
        A,
    )
    assert (made.total, made.done) == (2, 0)


@pytest.mark.parametrize("count", [0, MAX_RUN_ITEMS + 1])
def test_a_run_takes_some_items_but_not_too_many(count: int) -> None:
    """Nothing to do, or too much at once, is refused."""
    items = tuple(uuid.uuid4() for _ in range(count))

    with pytest.raises(ValidationError):
        EnrichmentRun.create(OWNER, RunKind.LINK, items, grants=None)


def test_results_move_it_on_and_the_summary_counts_them() -> None:
    """Linked, to review, and nothing found."""
    made = started(A, B, C)

    made.record(ItemResult(item_id=A, linked=(LINK,)))
    made.record(ItemResult(item_id=B, choose=("books",)))
    made.record(ItemResult(item_id=C))
    made.finish(NOW)

    assert made.status is EnrichmentRunStatus.FINISHED
    assert (made.done, made.linked, made.to_review, made.found_nothing) == (3, 1, 1, 1)
    assert made.next_item is None


def test_the_summary_counts_the_items_a_source_could_not_be_read_for() -> None:
    """Failed, whether or not the person has looked at it since."""
    made = started(A, B, C)

    made.record(ItemResult(item_id=A, failed=(("books", "timed out"),)))
    made.record(ItemResult(item_id=B, failed=(("books", "timed out"),), reviewed=True))
    made.record(ItemResult(item_id=C, linked=(LINK,)))

    assert (made.failed, made.to_review, made.found_nothing) == (2, 1, 0)


def test_a_result_for_any_other_item_is_ignored() -> None:
    """A late answer cannot shift the run on."""
    made = started()

    made.record(ItemResult(item_id=B))

    assert made.done == 0


def test_it_cannot_finish_with_items_left() -> None:
    """Every item gets a result first."""
    with pytest.raises(InvalidRunStateError):
        started().finish(NOW)


def test_it_gives_up_its_turn_and_is_taken_up_again() -> None:
    """Back to waiting, keeping what it has done."""
    made = started()
    made.record(ItemResult(item_id=A))

    made.yield_turn()
    assert made.status is EnrichmentRunStatus.QUEUED
    made.start(NOW)

    assert (made.status, made.next_item) == (EnrichmentRunStatus.RUNNING, B)


def test_a_run_interrupted_while_running_is_taken_up_again() -> None:
    """After a restart it carries on."""
    made = started()
    made.start(NOW)

    assert made.status is EnrichmentRunStatus.RUNNING


def test_pause_resume_and_cancel() -> None:
    """The person's controls."""
    made = started()
    made.pause()
    assert made.status is EnrichmentRunStatus.PAUSED
    with pytest.raises(InvalidRunStateError):
        made.start(NOW)
    made.resume()
    assert (made.status, made.is_over) == (EnrichmentRunStatus.QUEUED, False)
    made.cancel(NOW)

    assert (made.status, made.finished_at, made.is_over) == (
        EnrichmentRunStatus.CANCELLED,
        NOW,
        True,
    )
    for act in (made.pause, made.resume, lambda: made.cancel(NOW)):
        with pytest.raises(InvalidRunStateError):
            act()


def test_the_item_being_worked_when_it_is_paused_is_still_kept() -> None:
    """Its links were made, so they must be known."""
    made = started()
    made.pause()

    made.record(ItemResult(item_id=A, linked=(LINK,)))

    assert made.linked == 1


def test_a_failed_run_says_why() -> None:
    """Such as an owner who can no longer link."""
    made = started()

    made.fail("No longer allowed.", NOW)

    assert (made.status, made.failure) == (
        EnrichmentRunStatus.FAILED,
        "No longer allowed.",
    )


def test_only_a_run_that_is_over_can_be_undone_and_only_once() -> None:
    """Undoing a moving run would race it."""
    made = started()
    with pytest.raises(InvalidRunStateError):
        made.mark_undone(NOW)
    made.cancel(NOW)

    made.mark_undone(NOW)

    assert made.undone_at == NOW
    with pytest.raises(InvalidRunStateError):
        made.mark_undone(NOW)


def test_a_dismissed_item_leaves_the_review_list() -> None:
    """Only an item that has a result can be dismissed."""
    made = started()
    made.record(ItemResult(item_id=A, failed=(("books", "Down."),)))

    made.dismiss(A)

    assert made.to_review == 0
    with pytest.raises(ValidationError):
        made.dismiss(B)
