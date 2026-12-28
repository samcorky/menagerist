"""Starting, steering, working and undoing runs in the enrichment queue."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, NoReturn

import pytest
import time_machine

from app.modules.enrichment.adapters.persistence.in_memory_collection_finding_repository import (  # noqa: E501
    InMemoryCollectionFindingRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_link_repository import (  # noqa: E501
    InMemoryEnrichmentLinkRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_run_repository import (  # noqa: E501
    InMemoryEnrichmentRunRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_link_history import (
    InMemoryLinkHistory,
)
from app.modules.enrichment.adapters.persistence.in_memory_rejected_match_repository import (  # noqa: E501
    InMemoryRejectedMatchRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_type_source_repository import (  # noqa: E501
    InMemoryTypeSourceRepository,
)
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    create_in_memory_enrichment_uow,
)
from app.modules.enrichment.adapters.platform.in_memory_run_writes import (
    InMemoryRunWrites,
)
from app.modules.enrichment.application.auto_link_item import (
    ItemLinkOutcome,
    LinkedRecord,
)
from app.modules.enrichment.application.enrich_now import (
    EnrichNowCommand,
    EnrichNowResult,
    EnrichOutcome,
)
from app.modules.enrichment.application.enrichment_runs import (
    ENRICHMENT_QUEUE_JOB,
    CancelEnrichmentRun,
    DismissRunItem,
    DismissRunItemCommand,
    EnrichmentRunCommand,
    GetEnrichmentRun,
    PauseEnrichmentRun,
    ResumeEnrichmentRun,
    RunUndone,
    StartEnrichmentRun,
    StartEnrichmentRunCommand,
    UndoEnrichmentRun,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.run_enrichment_queue import (
    RunEnrichmentQueue,
    RunEnrichmentQueueCommand,
)
from app.modules.enrichment.application.scan_item_for_gaps import ItemScanOutcome
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.enrichment_run import (
    EnrichmentRun,
    EnrichmentRunStatus,
    FillField,
    RunKind,
)
from app.modules.enrichment.domain.errors import (
    InvalidRunStateError,
    ItemNotFoundError,
    RunNotFoundError,
    SourceStoppedAnsweringError,
)
from app.modules.enrichment.domain.link_history import LinkAction, Origin
from app.modules.enrichment.ports.unit_of_work import (
    EnrichmentRepos,
    EnrichmentUnitOfWork,
)
from app.shared_kernel.access import Content, System
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR, Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ValidationError
from app.shared_kernel.job_queue import InMemoryJobQueue

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
ONE, TWO, THREE = (uuid.uuid4() for _ in range(3))
NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)
MINE = ContentFilter.of(ALICE.id)


class _Linker:
    """Stands in for linking one item: each call takes the next scripted outcome."""

    def __init__(self, world: _World) -> None:
        self.world = world
        self.script: dict[uuid.UUID, list[object]] = {}
        self.calls: list[tuple[uuid.UUID, uuid.UUID]] = []
        self.takes = timedelta()
        self.clock: Any = None

    async def __call__(self, item_id: uuid.UUID, actor: Actor) -> ItemLinkOutcome:
        """Take the next step scripted for the item."""
        self.calls.append((actor.id, item_id))
        if self.clock:
            self.clock.shift(self.takes)
        queued = self.script.get(item_id)
        step = queued.pop(0) if queued else None
        if isinstance(step, Exception):
            raise step
        if callable(step):
            await step()
            step = None
        if isinstance(step, ItemLinkOutcome):
            return step
        link = EnrichmentLink.create(actor.id, item_id, "books", "author", "A1", {})
        await self.world.repos.links.add(link)
        return ItemLinkOutcome(
            item_id=item_id,
            linked=(
                LinkedRecord(
                    link_id=link.id, provider="books", external_id="A1", title="A"
                ),
            ),
        )


def _fields(*keys: str) -> tuple[FillField, ...]:
    return tuple(FillField(key=k, title=k.title(), value=None) for k in keys)


def _keys(fields: tuple[FillField, ...]) -> tuple[str, ...]:
    return tuple(f.key for f in fields)


class _Filler:
    """Stands in for reading what an item's sources would fill in."""

    def __init__(self) -> None:
        self.found: dict[uuid.UUID, tuple[FillField, ...]] = {}
        self.fails: dict[uuid.UUID, Exception] = {}
        self.calls: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def __call__(self, item_id: uuid.UUID, actor: Actor) -> tuple[FillField, ...]:
        """Return the scripted fields for the item, or raise its scripted failure."""
        self.calls.append((actor.id, item_id))
        if item_id in self.fails:
            raise self.fails[item_id]
        return self.found.get(item_id, ())


class _Enricher:
    """Stands in for enriching one item at once: records each command it is given."""

    def __init__(self) -> None:
        # One answer, or a list taken one a call.
        self.answers: dict[
            uuid.UUID, EnrichNowResult | Exception | list[EnrichNowResult]
        ] = {}
        self.commands: list[EnrichNowCommand] = []

    async def __call__(
        self, command: EnrichNowCommand, actor: Actor
    ) -> EnrichNowResult:
        """Return the item's scripted result, or raise its scripted failure."""
        self.commands.append(command)
        answer = self.answers.get(
            command.item_id, EnrichNowResult(outcome=EnrichOutcome.NOTHING_TO_FILL)
        )
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


class _Scanner:
    """Stands in for scanning one item for gaps: each call takes a scripted outcome."""

    def __init__(self) -> None:
        self.script: dict[uuid.UUID, list[object]] = {}
        self.calls: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def __call__(self, item_id: uuid.UUID, actor: Actor) -> ItemScanOutcome:
        """Take the next step scripted for the item; by default one gap is found."""
        self.calls.append((actor.id, item_id))
        queued = self.script.get(item_id)
        step = queued.pop(0) if queued else None
        if isinstance(step, Exception):
            raise step
        if isinstance(step, ItemScanOutcome):
            return step
        return ItemScanOutcome(item_id=item_id, found=1)


class _Actors:
    def __init__(self) -> None:
        self.gone: set[uuid.UUID] = set()

    async def actor_for(
        self, owner_id: uuid.UUID, grants: frozenset[str] | None
    ) -> Actor | None:
        if owner_id in self.gone:
            return None
        return Actor(id=owner_id, roles=frozenset({"member"}), grants=grants)


class _World:
    def __init__(self) -> None:
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
            history=InMemoryLinkHistory(),
        )
        self.jobs = InMemoryJobQueue()
        self.linker = _Linker(self)
        self.filler = _Filler()
        self.scanner = _Scanner()
        self.enricher = _Enricher()
        self.actors = _Actors()
        self.writes = InMemoryRunWrites()
        self.slept: list[float] = []

    def uow(self) -> EnrichmentUnitOfWork:
        """A fresh unit of work."""
        return create_in_memory_enrichment_uow(self.repos)

    async def start(
        self,
        *items: uuid.UUID,
        actor: Actor = ALICE,
        kind: RunKind = RunKind.LINK,
    ) -> EnrichmentRun:
        use_case = StartEnrichmentRun(self.uow(), InMemoryAccessGuard(), self.jobs)
        return await use_case.handle(
            StartEnrichmentRunCommand(kind=kind, item_ids=items or (ONE, TWO)), actor
        )

    async def steer(
        self, use_case: type, run: EnrichmentRun, actor: Actor = ALICE
    ) -> object:
        built = (
            use_case(self.uow(), InMemoryAccessGuard(), self.jobs)
            if use_case is ResumeEnrichmentRun
            else use_case(self.uow(), InMemoryAccessGuard(), self.writes)
            if use_case is UndoEnrichmentRun
            else use_case(self.uow(), InMemoryAccessGuard())
        )
        return await built.handle(EnrichmentRunCommand(run_id=run.id), actor)

    async def work(self) -> int:
        async def pause(seconds: float) -> None:
            self.slept.append(seconds)

        use_case = RunEnrichmentQueue(
            self.uow,
            InMemoryAccessGuard(),
            self.actors,
            self.linker,
            self.filler,
            self.scanner,
            self.enricher,
            self.jobs,
            pause=pause,
        )
        return await use_case.handle(RunEnrichmentQueueCommand(), SYSTEM_ACTOR)

    async def read(self, run: EnrichmentRun) -> EnrichmentRun:
        found = await self.repos.runs.get(run.id, scope=ContentFilter.everyone())
        assert found is not None
        return found

    async def links(self, item: uuid.UUID) -> list[EnrichmentLink]:
        return await self.repos.links.list_for_item(item, scope=MINE)


def test_each_part_of_the_queue_states_who_may_use_it() -> None:
    """Starting and steering write; reading reads; working is the system's."""
    write = Content(EnrichmentPermission.SOURCE_WRITE)
    for use_case in (
        StartEnrichmentRun,
        PauseEnrichmentRun,
        ResumeEnrichmentRun,
        CancelEnrichmentRun,
        DismissRunItem,
        UndoEnrichmentRun,
    ):
        assert use_case.access == write
    assert GetEnrichmentRun.access == Content(EnrichmentPermission.SOURCE_READ)
    assert RunEnrichmentQueue.access == System()


async def test_starting_a_run_queues_it_and_asks_for_the_job() -> None:
    """The worker picks it up."""
    world = _World()

    run = await world.start()

    assert (await world.read(run)).status is EnrichmentRunStatus.QUEUED
    assert world.jobs.requests == [(ENRICHMENT_QUEUE_JOB, ALICE.id)]


async def test_the_worker_links_each_item_as_its_owner_and_finishes() -> None:
    """One result per item, in order."""
    world = _World()
    run = await world.start()

    assert await world.work() == 2

    done = await world.read(run)
    assert (done.status, done.done, done.linked) == (EnrichmentRunStatus.FINISHED, 2, 2)
    assert world.linker.calls == [(ALICE.id, ONE), (ALICE.id, TWO)]


async def test_a_long_run_works_in_slices_and_people_take_turns() -> None:
    """After its slice it waits behind the others, and the job is asked for again."""
    with time_machine.travel(NOW, tick=False) as clock:
        world = _World()
        mine = await world.start(ONE, TWO)
        clock.shift(timedelta(seconds=1))
        yours = await world.start(THREE, actor=BOB)
        world.linker.clock, world.linker.takes = clock, timedelta(minutes=2)
        world.jobs.requests.clear()

        assert await world.work() == 1

        assert (await world.read(mine)).status is EnrichmentRunStatus.QUEUED
        assert world.jobs.requests != []
        await world.work()

    assert [item for _, item in world.linker.calls] == [ONE, THREE]
    assert (await world.read(yours)).status is EnrichmentRunStatus.FINISHED


async def test_a_run_left_running_by_a_restart_carries_on() -> None:
    """From the item it had reached."""
    world = _World()
    run = await world.start()
    left = await world.read(run)
    left.start(NOW)
    await world.repos.runs.save(left)

    await world.work()

    assert (await world.read(run)).status is EnrichmentRunStatus.FINISHED


@pytest.mark.parametrize(
    ("control", "status"),
    [
        (PauseEnrichmentRun, EnrichmentRunStatus.PAUSED),
        (CancelEnrichmentRun, EnrichmentRunStatus.CANCELLED),
    ],
)
async def test_pausing_or_cancelling_stops_it_after_the_item_in_hand(
    control: type, status: EnrichmentRunStatus
) -> None:
    """That item's links are kept."""
    world = _World()
    run = await world.start(ONE, TWO)

    async def stop() -> None:
        await world.steer(control, run)

    world.linker.script[ONE] = [stop]

    await world.work()

    stopped = await world.read(run)
    assert (stopped.status, stopped.done) == (status, 1)


async def test_resuming_queues_it_and_asks_for_the_job() -> None:
    """It continues where it was."""
    world = _World()
    run = await world.start()
    await world.steer(PauseEnrichmentRun, run)
    world.jobs.requests.clear()

    await world.steer(ResumeEnrichmentRun, run)

    assert world.jobs.requests == [(ENRICHMENT_QUEUE_JOB, ALICE.id)]
    await world.work()
    assert (await world.read(run)).status is EnrichmentRunStatus.FINISHED


async def test_each_link_a_run_makes_is_timed() -> None:
    """The result says when each link was made."""
    world = _World()
    run = await world.start(ONE)
    world.linker.script[ONE] = [
        ItemLinkOutcome(
            item_id=ONE,
            linked=(
                LinkedRecord(
                    link_id=uuid.uuid4(), provider="films", external_id="f", title="F"
                ),
            ),
        )
    ]

    with time_machine.travel(NOW, tick=False):
        await world.work()

    [result] = (await world.read(run)).results
    assert [link.made_at for link in result.linked] == [NOW]


async def test_a_busy_source_is_waited_for_and_the_item_tried_again() -> None:
    """Links made on the first try are kept in the result."""
    world = _World()
    run = await world.start(ONE)
    first = ItemLinkOutcome(
        item_id=ONE,
        linked=(
            LinkedRecord(
                link_id=uuid.uuid4(), provider="films", external_id="f", title="F"
            ),
        ),
        failed=(("books", "Busy."),),
        wait=2,
    )
    world.linker.script[ONE] = [first]

    await world.work()

    [result] = (await world.read(run)).results
    assert world.slept == [2]
    assert [link.provider for link in result.linked] == ["films", "books"]
    assert result.failed == ()


@pytest.mark.parametrize(("wait", "tries"), [(3600, 1), (1, 3)])
async def test_a_source_busy_too_long_is_left_for_review(wait: int, tries: int) -> None:
    """A long pause, or one that keeps coming, is not sat out."""
    world = _World()
    run = await world.start(ONE)
    busy = ItemLinkOutcome(item_id=ONE, failed=(("books", "Busy."),), wait=wait)
    world.linker.script[ONE] = [busy] * 5

    await world.work()

    assert len(world.linker.calls) == tries
    assert (await world.read(run)).to_review == 1


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (ItemNotFoundError("gone"), "This item is no longer there."),
        (RuntimeError("secret path"), "The operation failed unexpectedly."),
    ],
)
async def test_an_item_that_cannot_be_worked_does_not_stop_the_run(
    error: Exception, reason: str
) -> None:
    """It goes on the review list with a safe reason."""
    world = _World()
    run = await world.start()
    world.linker.script[ONE] = [error]

    await world.work()

    done = await world.read(run)
    assert done.status is EnrichmentRunStatus.FINISHED
    assert done.results[0].failed == (("", reason),)


async def test_a_run_whose_owner_can_no_longer_act_fails() -> None:
    """Nothing is done in their name."""
    world = _World()
    run = await world.start()
    world.actors.gone.add(ALICE.id)

    await world.work()

    assert (await world.read(run)).status is EnrichmentRunStatus.FAILED
    assert world.linker.calls == []


async def test_undo_removes_only_the_links_still_as_the_run_made_them() -> None:
    """One filled from since, or changed, is the person's now."""
    world = _World()
    run = await world.start(ONE, TWO, THREE)
    await world.work()
    [filled] = await world.links(TWO)
    filled.record_fetch("A1", {"name": "digest"})
    await world.repos.links.save(filled)
    [moved] = await world.links(THREE)
    moved.relink("author", "A9", {})
    await world.repos.links.save(moved)

    assert await world.steer(UndoEnrichmentRun, run) == RunUndone(removed=1)
    assert world.writes.put_back_by == []

    assert await world.links(ONE) == []
    assert len(await world.links(TWO)) == 1
    assert len(await world.links(THREE)) == 1
    assert (await world.read(run)).undone_at is not None
    history = world.repos.history
    assert isinstance(history, InMemoryLinkHistory)
    [(removal, _)] = [
        entry for entry in history.recorded if entry[0].action is LinkAction.REMOVED
    ]
    assert removal.origin == Origin(cause="undo", run_id=run.id)


async def test_an_item_can_be_dismissed_from_the_review_list() -> None:
    """The run keeps its result."""
    world = _World()
    run = await world.start(ONE)
    world.linker.script[ONE] = [ItemLinkOutcome(item_id=ONE, choose=("books",))]
    await world.work()

    await DismissRunItem(world.uow(), InMemoryAccessGuard()).handle(
        DismissRunItemCommand(run_id=run.id, item_id=ONE), ALICE
    )

    assert (await world.read(run)).to_review == 0


async def test_another_persons_run_is_not_found() -> None:
    """For reading and for every control."""
    world = _World()
    run = await world.start()

    with pytest.raises(RunNotFoundError):
        await GetEnrichmentRun(world.repos, InMemoryAccessGuard()).handle(
            EnrichmentRunCommand(run_id=run.id), BOB
        )
    with pytest.raises(RunNotFoundError):
        await world.steer(CancelEnrichmentRun, run, BOB)
    assert (await world.read(run)).status is EnrichmentRunStatus.QUEUED


async def test_an_empty_queue_does_nothing() -> None:
    """The job just ends."""
    world = _World()

    assert await world.work() == 0
    assert world.jobs.requests == []


async def test_a_linker_that_raises_a_busy_error_is_still_recorded() -> None:
    """Whatever goes wrong, the run moves on."""
    world = _World()
    run = await world.start(ONE)

    async def explode() -> NoReturn:
        raise ValueError

    world.linker.script[ONE] = [explode]

    await world.work()

    assert (await world.read(run)).status is EnrichmentRunStatus.FINISHED


async def test_a_person_reads_their_own_run() -> None:
    """With how far it has got."""
    world = _World()
    run = await world.start()

    found = await GetEnrichmentRun(world.repos, InMemoryAccessGuard()).handle(
        EnrichmentRunCommand(run_id=run.id), ALICE
    )

    assert (found.id, found.done, found.total) == (run.id, 0, 2)


async def test_a_run_that_vanishes_before_it_is_taken_up_is_let_go() -> None:
    """Removed between being listed and being read."""
    world = _World()
    await world.start()
    listed = await world.repos.runs.list_waiting()

    class _Vanished(InMemoryEnrichmentRunRepository):
        seen = False

        async def list_waiting(self) -> list[EnrichmentRun]:
            """List the run once, though it is no longer stored."""
            first, self.seen = not self.seen, True
            return listed if first else []

    world.repos.runs = _Vanished()

    assert await world.work() == 0


async def test_a_link_run_does_not_read_what_to_fill() -> None:
    """Only a fill run asks the sources what they would put in the item."""
    world = _World()
    run = await world.start(ONE)

    await world.work()

    assert world.filler.calls == []
    assert (await world.read(run)).results[0].fill == ()


async def test_a_fill_run_links_then_names_the_fields_it_would_fill() -> None:
    """Nothing is written: the fields wait for the person."""
    world = _World()
    world.filler.found[ONE] = _fields("year", "tags")
    run = await world.start(ONE, TWO, kind=RunKind.FILL)

    await world.work()

    done = await world.read(run)
    assert world.filler.calls == [(ALICE.id, ONE), (ALICE.id, TWO)]
    assert [_keys(r.fill) for r in done.results] == [("year", "tags"), ()]
    assert (done.linked, done.to_fill, done.to_review) == (2, 1, 0)
    assert done.found_nothing == 0


async def test_a_fill_that_fails_is_listed_for_review_beside_the_link() -> None:
    """The item stays linked; the failure is the person's to see."""
    world = _World()
    world.filler.fails[ONE] = RuntimeError("source down")
    run = await world.start(ONE, kind=RunKind.FILL)

    await world.work()

    (result,) = (await world.read(run)).results
    assert len(result.linked) == 1
    assert result.fill == ()
    assert result.failed[0][0] == ""
    assert result.needs_review


async def test_an_applied_fill_is_noted_and_leaves_the_review_list() -> None:
    """The fields written are kept on the item's result."""
    world = _World()
    world.filler.found[ONE] = _fields("year")
    run = await world.start(ONE, kind=RunKind.FILL)
    await world.work()
    done = await world.read(run)

    done.mark_written(ONE, ["year"])

    (result,) = done.results
    assert (result.written, result.fill, result.needs_review) == (("year",), (), False)
    assert (done.to_fill, done.filled) == (0, 1)
    with pytest.raises(ValidationError):
        done.mark_written(THREE, ["year"])


async def test_a_scan_run_scans_each_item_and_counts_the_gaps() -> None:
    """It links nothing, and a scan has no matches to confirm."""
    world = _World()
    world.scanner.script[TWO] = [ItemScanOutcome(item_id=TWO, found=0)]
    run = await world.start(ONE, TWO, kind=RunKind.SCAN)

    await world.work()

    done = await world.read(run)
    assert world.scanner.calls == [(ALICE.id, ONE), (ALICE.id, TWO)]
    assert world.linker.calls == []
    assert (done.found, done.linked, done.to_review, done.found_nothing) == (1, 0, 0, 1)


async def test_a_scan_that_could_not_read_a_source_says_so_quietly() -> None:
    """A failure is on the item's result, not a match for the person to confirm."""
    world = _World()
    world.scanner.script[ONE] = [
        ItemScanOutcome(item_id=ONE, failed=(("tmdb", "Down."),))
    ]
    run = await world.start(ONE, kind=RunKind.SCAN)

    await world.work()

    done = await world.read(run)
    assert done.failed == 1
    assert done.to_review == 0


async def test_a_scan_waits_for_a_busy_source_and_tries_the_item_again() -> None:
    """The gaps found before the pause are not lost: the retry finds them again."""
    world = _World()
    world.scanner.script[ONE] = [
        ItemScanOutcome(item_id=ONE, failed=(("tmdb", "Busy."),), wait=2)
    ]
    run = await world.start(ONE, kind=RunKind.SCAN)

    await world.work()

    [result] = (await world.read(run)).results
    assert world.slept == [2]
    assert len(world.scanner.calls) == 2
    assert (result.found, result.failed) == (1, ())


@pytest.mark.parametrize(("wait", "tries"), [(3600, 1), (1, 3)])
async def test_a_scan_does_not_sit_out_a_source_that_stays_busy(
    wait: int, tries: int
) -> None:
    """A long pause, or one that keeps coming, leaves the item with what it found."""
    world = _World()
    run = await world.start(ONE, kind=RunKind.SCAN)
    busy = ItemScanOutcome(item_id=ONE, failed=(("tmdb", "Busy."),), wait=wait)
    world.scanner.script[ONE] = [busy] * 5

    await world.work()

    assert len(world.scanner.calls) == tries
    assert (await world.read(run)).failed == 1


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (ItemNotFoundError("gone"), "This item is no longer there."),
        (RuntimeError("secret path"), "The operation failed unexpectedly."),
    ],
)
async def test_an_item_that_cannot_be_scanned_does_not_stop_the_run(
    error: Exception, reason: str
) -> None:
    """Its reason is worded for a person and the run goes on."""
    world = _World()
    world.scanner.script[ONE] = [error]
    run = await world.start(ONE, TWO, kind=RunKind.SCAN)

    await world.work()

    done = await world.read(run)
    assert done.results[0].failed == (("", reason),)
    assert done.results[1].found == 1


async def _linked(world: _World, *items: uuid.UUID) -> None:
    for item in items:
        await world.repos.links.add(
            EnrichmentLink.create(ALICE.id, item, "films", "movie", f"m-{item}", {})
        )


async def test_an_enrich_run_fills_each_linked_item_at_once_without_linking() -> None:
    """Written by the run, so it is undone together; what differs waits for review."""
    world = _World()
    await _linked(world, ONE, TWO)
    world.enricher.answers[ONE] = EnrichNowResult(
        outcome=EnrichOutcome.FILLED, applied=["year", "tags"], skipped=["title"]
    )
    run = await world.start(ONE, TWO, kind=RunKind.ENRICH)

    await world.work()

    done = await world.read(run)
    asked = [(c.item_id, c.link, c.run_id, c.cover) for c in world.enricher.commands]
    assert asked == [
        (ONE, False, run.id, False),
        (TWO, False, run.id, False),
    ]
    assert world.linker.calls == []
    first, second = done.results
    assert (first.written, first.differs) == (("year", "tags"), ("title",))
    assert (done.filled, done.to_review, done.unlinked) == (1, 1, 0)
    assert second.needs_review is False
    assert done.found_nothing == 1


async def test_an_enrich_run_leaves_an_item_with_no_link_and_counts_it() -> None:
    """Linking is a link run's work, not this one's."""
    world = _World()
    await _linked(world, ONE)
    run = await world.start(ONE, TWO, kind=RunKind.ENRICH)

    await world.work()

    done = await world.read(run)
    assert [c.item_id for c in world.enricher.commands] == [ONE]
    assert done.unlinked == 1
    assert done.results[1].unlinked is True
    assert done.found_nothing == 1


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (ItemNotFoundError("gone"), "This item is no longer there."),
        (RuntimeError("source down"), None),
        (
            SourceStoppedAnsweringError("Now no source offers a value for 'year'."),
            "A source stopped answering part way, so nothing was written. Try again.",
        ),
    ],
)
async def test_an_item_an_enrich_run_cannot_fill_is_listed_for_review(
    failure: Exception, reason: str | None
) -> None:
    """The rest of the run goes on."""
    world = _World()
    await _linked(world, ONE, TWO)
    world.enricher.answers[ONE] = failure
    run = await world.start(ONE, TWO, kind=RunKind.ENRICH)

    await world.work()

    done = await world.read(run)
    (source, why) = done.results[0].failed[0]
    assert source == ""
    if reason is not None:
        assert why == reason
    assert done.to_review == 1
    assert len(done.results) == 2


async def test_undoing_an_enrich_run_puts_back_what_it_wrote() -> None:
    """From the items' history, through the run's own undo."""
    world = _World()
    await _linked(world, ONE)
    world.enricher.answers[ONE] = EnrichNowResult(
        outcome=EnrichOutcome.FILLED, applied=["year"]
    )
    run = await world.start(ONE, kind=RunKind.ENRICH)
    await world.work()
    world.writes.written[run.id] = 1

    assert await world.steer(UndoEnrichmentRun, run) == RunUndone(removed=0, restored=1)
    assert world.writes.put_back_by == [(run.id, ALICE.id)]
    assert (await world.read(run)).undone_at is not None


async def test_an_enrich_run_not_over_is_not_put_back() -> None:
    """Nothing is undone while it may still write."""
    world = _World()
    run = await world.start(ONE, kind=RunKind.ENRICH)

    with pytest.raises(InvalidRunStateError):
        await world.steer(UndoEnrichmentRun, run)
    assert world.writes.put_back_by == []


async def test_an_enrich_run_lists_an_item_whose_source_did_not_answer() -> None:
    """Worth trying again, so not counted as having nothing to fill."""
    world = _World()
    await _linked(world, ONE, TWO)
    world.enricher.answers[ONE] = EnrichNowResult(
        outcome=EnrichOutcome.FILLED,
        applied=["year"],
        review={"books": "Books is busy.", "films": "Nothing fits."},
        unanswered={"books": "Books is busy."},
    )
    world.enricher.answers[TWO] = EnrichNowResult(
        outcome=EnrichOutcome.NEEDS_REVIEW, review={"books": "No match yet."}
    )
    run = await world.start(ONE, TWO, kind=RunKind.ENRICH)

    await world.work()

    done = await world.read(run)
    first, second = done.results
    assert first.failed == (("books", "Books is busy."),)
    assert first.written == ("year",)
    assert second.failed == (("books", "No match yet."),)
    assert (done.to_review, done.found_nothing) == (2, 0)


async def _scheduled(world: _World, *items: uuid.UUID) -> EnrichmentRun:
    """An enrich run the scheduled check queued for Alice."""
    run = EnrichmentRun.create(
        ALICE.id, RunKind.ENRICH, items, grants=None, scheduled=True
    )
    await world.repos.runs.add(run)
    return run


async def test_a_scheduled_enrich_run_links_each_item_first() -> None:
    """As the fill run it stands in for would, so a new link is filled from too."""
    world = _World()
    await _linked(world, ONE)
    world.enricher.answers[TWO] = EnrichNowResult(
        outcome=EnrichOutcome.FILLED, applied=["year"]
    )
    run = await _scheduled(world, ONE, TWO)

    await world.work()

    done = await world.read(run)
    assert [item for _, item in world.linker.calls] == [ONE, TWO]
    assert [c.item_id for c in world.enricher.commands] == [ONE, TWO]
    assert [link.provider for link in done.results[1].linked] == ["books"]
    assert done.results[1].written == ("year",)
    assert done.unlinked == 0


async def test_a_scheduled_enrich_run_counts_an_item_it_could_not_link() -> None:
    """Nothing to fill from, so it is left, with what the linking found."""
    world = _World()
    world.linker.script[ONE] = [
        ItemLinkOutcome(item_id=ONE, failed=(("films", "Nothing fits."),))
    ]
    run = await _scheduled(world, ONE)

    await world.work()

    done = await world.read(run)
    assert world.enricher.commands == []
    assert done.results[0].unlinked is True
    assert done.results[0].failed == (("films", "Nothing fits."),)


async def test_an_enrich_run_tries_a_busy_source_again_after_a_pause() -> None:
    """What the first go wrote is kept; the second fills only what is still empty."""
    world = _World()
    await _linked(world, ONE)
    world.enricher.answers[ONE] = [
        EnrichNowResult(
            outcome=EnrichOutcome.FILLED,
            applied=["year"],
            review={"books": "Books is busy."},
            unanswered={"books": "Books is busy."},
        ),
        EnrichNowResult(outcome=EnrichOutcome.FILLED, applied=["pages", "year"]),
    ]
    run = await world.start(ONE, kind=RunKind.ENRICH)

    await world.work()

    done = await world.read(run)
    assert world.slept == [5]
    assert done.results[0].written == ("year", "pages")
    assert done.results[0].failed == ()


async def test_an_enrich_run_gives_up_on_a_source_busy_every_time() -> None:
    """After its tries the item waits for its person, the pauses growing."""
    world = _World()
    await _linked(world, ONE)
    world.enricher.answers[ONE] = [
        EnrichNowResult(
            outcome=EnrichOutcome.NOTHING_TO_FILL,
            review={"books": "Books is busy."},
            unanswered={"books": "Books is busy."},
        )
    ]
    run = await world.start(ONE, kind=RunKind.ENRICH)

    await world.work()

    done = await world.read(run)
    assert world.slept == [5, 10]
    assert len(world.enricher.commands) == 3
    assert done.results[0].failed == (("books", "Books is busy."),)
