"""A run in the enrichment queue: work over many items, done in the background."""

import uuid
from collections.abc import Iterable  # noqa: TC003
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Final

from app.modules.enrichment.domain.errors import InvalidRunStateError
from app.shared_kernel.errors import ValidationError
from app.shared_kernel.mixins import Identifiable, Owned, Timestamped

MAX_RUN_ITEMS: Final = 1000


class RunKind(StrEnum):
    """The work a run does on each item."""

    LINK = "link"
    FILL = "fill"
    SCAN = "scan"
    # Fill the empty fields of items already linked, at once, without linking.
    ENRICH = "enrich"


class EnrichmentRunStatus(StrEnum):
    """Where a run has got to."""

    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    FINISHED = "finished"
    CANCELLED = "cancelled"
    FAILED = "failed"


_OVER: Final = frozenset(
    {
        EnrichmentRunStatus.FINISHED,
        EnrichmentRunStatus.CANCELLED,
        EnrichmentRunStatus.FAILED,
    }
)
_WAITING: Final = frozenset({EnrichmentRunStatus.QUEUED, EnrichmentRunStatus.RUNNING})


@dataclass(frozen=True, kw_only=True)
class MadeLink:
    """A link a run made, kept so the run can be undone.

    `made_at` is when it was made; a run from before that was kept has none.
    `because` says why, when sources agreeing on the item made it.
    """

    link_id: uuid.UUID
    provider: str
    external_id: str
    title: str
    made_at: datetime | None = None
    because: str = ""


@dataclass(frozen=True, kw_only=True)
class FillField:
    """A field a fill run would write: its key, what the type calls it, the value."""

    key: str
    title: str
    value: object


@dataclass(frozen=True, kw_only=True)
class ItemResult:
    """What became of one item.

    `choose` names the sources holding several candidates, and `failed` pairs a
    source (empty when it was not one) with why. `fill` holds the item fields a fill
    run found something to write into, with a preview of the value, that nothing has
    yet written, and `written` those a person's apply then wrote, which it takes out
    of `fill`. `reviewed`
    takes it off the list of items waiting for the person. A scan run's `found` counts
    the gaps it recorded for the item. An enrich run writes at once, into
    `written`; `differs` names the fields a source holds another value for, left for
    the person to review, and `unlinked` marks an item with no link, left alone.
    """

    item_id: uuid.UUID
    linked: tuple[MadeLink, ...] = ()
    choose: tuple[str, ...] = ()
    failed: tuple[tuple[str, str], ...] = ()
    fill: tuple[FillField, ...] = ()
    written: tuple[str, ...] = ()
    reviewed: bool = False
    found: int = 0
    differs: tuple[str, ...] = ()
    unlinked: bool = False

    @property
    def needs_review(self) -> bool:
        """Whether the person has something left to do about it."""
        return bool(self.choose or self.failed or self.differs) and not self.reviewed

    @property
    def waiting_to_fill(self) -> bool:
        """Whether fields are found for it that are still to be written."""
        return bool(self.fill)


@dataclass(kw_only=True, eq=False)
class EnrichmentRun(Identifiable, Owned, Timestamped):
    """Items to work through in order, and a result for each one done.

    `grants` caps what the run may do, as the token that started it was capped.
    """

    kind: RunKind
    status: EnrichmentRunStatus
    item_ids: tuple[uuid.UUID, ...]
    results: tuple[ItemResult, ...] = ()
    grants: frozenset[str] | None = None
    # Queued by the scheduled source check, not by the person.
    scheduled: bool = False
    started_at: datetime | None = None
    finished_at: datetime | None = None
    undone_at: datetime | None = None
    failure: str | None = None

    @classmethod
    def create(
        cls,
        owner_id: uuid.UUID,
        kind: RunKind,
        item_ids: Iterable[uuid.UUID],
        *,
        grants: frozenset[str] | None,
        scheduled: bool = False,
    ) -> EnrichmentRun:
        """Queue a run over each of `item_ids` once, in the order given.

        `scheduled` marks a run the scheduled source check queued.

        Raises:
            ValidationError: With no items, or more than `MAX_RUN_ITEMS`.
        """
        items = tuple(dict.fromkeys(item_ids))
        if not items:
            raise ValidationError("Choose at least one item.")
        if len(items) > MAX_RUN_ITEMS:
            msg = f"A run takes at most {MAX_RUN_ITEMS} items."
            raise ValidationError(msg)
        now = datetime.now(UTC)
        return cls(
            id=uuid.uuid7(),
            owner_id=owner_id,
            kind=kind,
            status=EnrichmentRunStatus.QUEUED,
            item_ids=items,
            grants=grants,
            scheduled=scheduled,
            created_at=now,
            updated_at=now,
        )

    @property
    def total(self) -> int:
        """How many items the run covers."""
        return len(self.item_ids)

    @property
    def done(self) -> int:
        """How many have a result."""
        return len(self.results)

    @property
    def next_item(self) -> uuid.UUID | None:
        """The item to work next, or `None` when every one has a result."""
        return self.item_ids[self.done] if self.done < self.total else None

    @property
    def linked(self) -> int:
        """How many links it made."""
        return sum(len(result.linked) for result in self.results)

    @property
    def to_review(self) -> int:
        """How many items wait for the person; a scan has no matches to confirm."""
        if self.kind is RunKind.SCAN:
            return 0
        return sum(result.needs_review for result in self.results)

    @property
    def found(self) -> int:
        """How many gaps a scan recorded."""
        return sum(result.found for result in self.results)

    @property
    def to_fill(self) -> int:
        """How many items have fields found that nothing has written yet."""
        return sum(result.waiting_to_fill for result in self.results)

    @property
    def filled(self) -> int:
        """How many items had fields written by an apply."""
        return sum(bool(result.written) for result in self.results)

    @property
    def fields_written(self) -> int:
        """How many fields were written, across all its items."""
        return sum(len(result.written) for result in self.results)

    @property
    def unlinked(self) -> int:
        """How many items an enrich run left alone for having no link."""
        return sum(result.unlinked for result in self.results)

    @property
    def failed(self) -> int:
        """How many items a source could not be read for, reviewed or not."""
        return sum(bool(result.failed) for result in self.results)

    @property
    def found_nothing(self) -> int:
        """How many items it could do nothing for, with nothing to review."""
        return sum(
            not (
                r.linked
                or r.choose
                or r.failed
                or r.fill
                or r.written
                or r.found
                or r.differs
                or r.unlinked
            )
            for r in self.results
        )

    @property
    def is_over(self) -> bool:
        """Whether it will do no more."""
        return self.status in _OVER

    def start(self, now: datetime) -> None:
        """Take up a waiting run, or one a restart left running."""
        self._require(_WAITING, "start")
        self.status = EnrichmentRunStatus.RUNNING
        self.started_at = self.started_at or now
        self.touch()

    def record(self, result: ItemResult) -> None:
        """Keep the next item's result; one for any other item is ignored.

        Kept even when the run was paused or cancelled while the item was worked,
        since what it made must be known.
        """
        if result.item_id == self.next_item:
            self.results = (*self.results, result)
            self.touch()

    def finish(self, now: datetime) -> None:
        """End a running run with every item done."""
        self._require({EnrichmentRunStatus.RUNNING}, "finish")
        if self.next_item is not None:
            raise InvalidRunStateError("The run still has items to do.")
        self._end(EnrichmentRunStatus.FINISHED, now)

    def yield_turn(self) -> None:
        """Go back to waiting, so other runs get a turn."""
        self._require({EnrichmentRunStatus.RUNNING}, "set aside")
        self.status = EnrichmentRunStatus.QUEUED
        self.touch()

    def pause(self) -> None:
        """Stop working it until it is resumed."""
        self._require(_WAITING, "pause")
        self.status = EnrichmentRunStatus.PAUSED
        self.touch()

    def resume(self) -> None:
        """Queue a paused run again."""
        self._require({EnrichmentRunStatus.PAUSED}, "resume")
        self.status = EnrichmentRunStatus.QUEUED
        self.touch()

    def cancel(self, now: datetime) -> None:
        """End it, keeping what was done."""
        self._require({*_WAITING, EnrichmentRunStatus.PAUSED}, "cancel")
        self._end(EnrichmentRunStatus.CANCELLED, now)

    def fail(self, reason: str, now: datetime) -> None:
        """End it as unable to go on."""
        self._require(_WAITING, "fail")
        self.failure = reason
        self._end(EnrichmentRunStatus.FAILED, now)

    def mark_undone(self, now: datetime) -> None:
        """Note that what it made has been taken back."""
        self._require(_OVER, "undo")
        if self.undone_at is not None:
            raise InvalidRunStateError("This run has been undone already.")
        self.undone_at = now
        self.touch()

    def dismiss(self, item_id: uuid.UUID) -> None:
        """Take an item off the review list.

        Raises:
            ValidationError: If the run has no result for the item.
        """
        if all(result.item_id != item_id for result in self.results):
            raise ValidationError("The run has no result for that item.")
        self.results = tuple(
            replace(r, reviewed=True) if r.item_id == item_id else r
            for r in self.results
        )
        self.touch()

    def mark_written(self, item_id: uuid.UUID, written: Iterable[str]) -> None:
        """Note the fields an apply wrote into an item, so none is left to write.

        Raises:
            ValidationError: If the run has no result for the item.
        """
        if all(result.item_id != item_id for result in self.results):
            raise ValidationError("The run has no result for that item.")
        fields = tuple(written)
        self.results = tuple(
            replace(r, written=fields, fill=()) if r.item_id == item_id else r
            for r in self.results
        )
        self.touch()

    def _end(self, status: EnrichmentRunStatus, now: datetime) -> None:
        self.status = status
        self.finished_at = now
        self.touch()

    def _require(
        self,
        allowed: frozenset[EnrichmentRunStatus] | set[EnrichmentRunStatus],
        verb: str,
    ) -> None:
        if self.status not in allowed:
            msg = f"Cannot {verb} a run that is {self.status.value}."
            raise InvalidRunStateError(msg)
