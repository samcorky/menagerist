"""Queueing a fill run for each person whose linked items are due a check."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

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
from app.modules.enrichment.adapters.persistence.in_memory_rejected_match_repository import (  # noqa: E501
    InMemoryRejectedMatchRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_type_source_repository import (  # noqa: E501
    InMemoryTypeSourceRepository,
)
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    create_in_memory_enrichment_uow,
)
from app.modules.enrichment.adapters.platform.in_memory_item_types import (
    InMemoryItemTypes,
)
from app.modules.enrichment.application.enrichment_runs import ENRICHMENT_QUEUE_JOB
from app.modules.enrichment.application.schedule_fill_runs import (
    CHECKED_WITHIN,
    QueuedRuns,
    ScheduledCheck,
    ScheduleFillRuns,
    ScheduleFillRunsCommand,
)
from app.modules.enrichment.application.setting_keys import (
    SCHEDULED_CHECK,
    SCHEDULED_FILL,
)
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.enrichment_run import (
    MAX_RUN_ITEMS,
    EnrichmentRun,
    RunKind,
)
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import System
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.job_queue import InMemoryJobQueue

if TYPE_CHECKING:
    from app.shared_kernel.settings import SettingKey

ALICE, BOB = uuid.UUID(int=0xA1), uuid.UUID(int=0xB0)
NOW = datetime(2026, 12, 18, 9, tzinfo=UTC)


class _Preferences:
    """Each person's switches.

    The check is on unless they are named in `off`; filling in by itself is off unless
    they are named in `fill`.
    """

    def __init__(self) -> None:
        self.off: set[uuid.UUID] = set()
        self.fill: set[uuid.UUID] = set()

    async def get(
        self, key: SettingKey[bool], *, user_id: uuid.UUID | None = None
    ) -> bool:
        if key == SCHEDULED_FILL:
            return user_id in self.fill
        assert key == SCHEDULED_CHECK
        return user_id not in self.off


class _World:
    def __init__(self) -> None:
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
        )
        self.jobs = InMemoryJobQueue()
        self.preferences = _Preferences()
        self.item_types = InMemoryItemTypes()
        self.queued = 0
        self.check = ScheduledCheck()

    async def link(self, owner: uuid.UUID, count: int = 1) -> list[uuid.UUID]:
        items = [uuid.uuid7() for _ in range(count)]
        for item in items:
            await self.repos.links.add(
                EnrichmentLink.create(owner, item, "films", "movie", str(item), {})
            )
        return items

    async def checked(
        self,
        owner: uuid.UUID,
        items: list[uuid.UUID],
        kind: RunKind = RunKind.FILL,
        *,
        scheduled: bool = False,
    ) -> None:
        """A run of `kind` over the items, over now."""
        run = EnrichmentRun.create(owner, kind, items, grants=None, scheduled=scheduled)
        run.cancel(datetime.now(UTC))
        await self.repos.runs.add(run)

    async def waiting(self, owner: uuid.UUID, items: list[uuid.UUID]) -> None:
        """A fill run over the items, queued and not yet worked."""
        await self.repos.runs.add(
            EnrichmentRun.create(owner, RunKind.FILL, items, grants=None)
        )

    async def typed(
        self,
        owner: uuid.UUID,
        count: int = 1,
        *,
        sourced: bool = True,
        parent: TypeRef | None = None,
    ) -> list[uuid.UUID]:
        """Unlinked items of a new type, which has a source unless `sourced` is off."""
        type_ref = TypeRef(
            id=uuid.uuid7(),
            slug="film",
            parent_id=parent.id if parent else None,
            field_keys=frozenset(),
        )
        self.item_types.add_type(owner, type_ref)
        if sourced:
            sourced_type = parent or type_ref
            await self.repos.type_sources.replace_for_type(
                sourced_type.id,
                [TypeSource.create(owner, sourced_type.id, "tmdb", "movie", {})],
                owner_id=owner,
            )
        items = [uuid.uuid7() for _ in range(count)]
        for item in items:
            self.item_types.add_item(owner, item, ItemType(type=type_ref))
        return items

    async def schedule(self, *, every_item: bool = False) -> int:
        """Run the pass; how many fill runs it queued (scans are counted apart)."""
        before = len(await self.runs())
        self.check = await ScheduleFillRuns(
            create_in_memory_enrichment_uow(self.repos),
            InMemoryAccessGuard(),
            self.jobs,
            self.preferences,  # type: ignore[arg-type]
            self.item_types,
        ).handle(ScheduleFillRunsCommand(every_item=every_item), SYSTEM_ACTOR)
        self.queued = self.check.queued
        return len(await self.runs()) - before

    async def runs(self, kind: RunKind = RunKind.FILL) -> list[EnrichmentRun]:
        everyone = await self.repos.runs.list_for_owner(scope=ContentFilter.everyone())
        return [run for run in everyone if run.kind is kind]

    async def scans(self) -> list[EnrichmentRun]:
        return await self.runs(RunKind.SCAN)


@pytest.fixture
def world() -> _World:
    """No links and no runs."""
    return _World()


def test_scheduling_is_the_systems_to_do() -> None:
    """Nobody asks for it; the scheduler does."""
    assert ScheduleFillRuns.access == System()


@time_machine.travel(NOW, tick=False)
async def test_each_person_with_linked_items_gets_a_fill_run_over_them(
    world: _World,
) -> None:
    """Nothing is written; the run is one they could have started."""
    mine = await world.link(ALICE, 2)
    yours = await world.link(BOB)

    assert await world.schedule() == 2

    runs = {run.owner_id: run for run in await world.runs()}
    assert set(runs[ALICE].item_ids) == set(mine)
    assert runs[BOB].item_ids == tuple(yours)
    assert all(run.kind is RunKind.FILL for run in runs.values())
    assert world.jobs.requests == [(ENRICHMENT_QUEUE_JOB, SYSTEM_ACTOR.id)]


@time_machine.travel(NOW, tick=False)
async def test_nothing_is_queued_when_nothing_is_linked(world: _World) -> None:
    """No runs, and the queue is not asked for."""
    assert await world.schedule() == 0
    assert await world.runs() == []
    assert world.jobs.requests == []


@time_machine.travel(NOW, tick=False)
async def test_items_a_fill_run_covered_lately_are_left_for_later(
    world: _World,
) -> None:
    """Only the ones not yet checked are in the new run."""
    checked, due = await world.link(ALICE), await world.link(ALICE)
    await world.checked(ALICE, checked)

    assert await world.schedule() == 1

    newest = (await world.runs())[0]
    assert newest.item_ids == tuple(due)


@time_machine.travel(NOW, tick=False)
async def test_a_person_whose_items_were_all_checked_lately_gets_no_run(
    world: _World,
) -> None:
    """A schedule that comes round often does not check them again."""
    items = await world.link(ALICE, 2)
    await world.checked(ALICE, items)
    await world.checked(ALICE, items, RunKind.SCAN)

    assert await world.schedule() == 0
    assert world.queued == 0
    assert len(await world.runs()) == 1
    assert world.jobs.requests == []


async def test_items_checked_long_ago_are_due_again(world: _World) -> None:
    """The check comes round: a week later they are in a new run."""
    items = await world.link(ALICE, 2)
    with time_machine.travel(NOW - timedelta(days=7), tick=False):
        await world.checked(ALICE, items)

    with time_machine.travel(NOW, tick=False):
        assert await world.schedule() == 1

    newest = (await world.runs())[0]
    assert set(newest.item_ids) == set(items)


@time_machine.travel(NOW, tick=False)
async def test_a_link_run_or_another_persons_run_does_not_count_as_a_check(
    world: _World,
) -> None:
    """Only the person's own fill runs cover their items."""
    items = await world.link(ALICE)
    await world.checked(ALICE, items, RunKind.LINK)
    await world.checked(BOB, items)

    assert await world.schedule() == 1


@time_machine.travel(NOW, tick=False)
async def test_a_run_holds_at_most_a_runs_items_and_the_rest_wait(
    world: _World,
) -> None:
    """The oldest items go first."""
    items = await world.link(ALICE, MAX_RUN_ITEMS + 5)

    await world.schedule()

    (run,) = await world.runs()
    assert run.item_ids == tuple(sorted(items))[:MAX_RUN_ITEMS]


@time_machine.travel(NOW, tick=False)
async def test_a_person_who_turned_the_check_off_is_left_out(world: _World) -> None:
    """Their items are not read, and the others' still are."""
    await world.link(ALICE)
    mine = await world.link(BOB)
    world.preferences.off.add(ALICE)

    assert await world.schedule() == 1

    (run,) = await world.runs()
    assert (run.owner_id, run.item_ids) == (BOB, tuple(mine))


@time_machine.travel(NOW, tick=False)
async def test_nothing_is_queued_when_everyone_has_turned_it_off(
    world: _World,
) -> None:
    """The queue is not asked for."""
    await world.link(ALICE)
    world.preferences.off.add(ALICE)

    assert await world.schedule() == 0
    assert world.jobs.requests == []


@time_machine.travel(NOW, tick=False)
async def test_items_with_a_source_but_no_link_are_checked_behind_the_linked_ones(
    world: _World,
) -> None:
    """The run links what an id proves, so it covers items not linked yet."""
    unlinked = await world.typed(ALICE, 2)
    linked = await world.link(ALICE)

    assert await world.schedule() == 1

    assert (await world.runs())[0].item_ids == (*linked, *sorted(unlinked))


@time_machine.travel(NOW, tick=False)
async def test_items_of_a_type_with_no_source_are_left_alone(world: _World) -> None:
    """There is nothing to ask for them."""
    await world.typed(ALICE, 2, sourced=False)

    assert await world.schedule() == 0
    assert await world.runs() == []


@time_machine.travel(NOW, tick=False)
async def test_a_subtype_uses_its_parents_sources(world: _World) -> None:
    """An item of a subtype is asked at the sources its parent type has."""
    parent = TypeRef(
        id=uuid.uuid7(), slug="media", parent_id=None, field_keys=frozenset()
    )
    child_items = await world.typed(ALICE, parent=parent)

    assert await world.schedule() == 1
    assert (await world.runs())[0].item_ids == tuple(child_items)


@time_machine.travel(NOW, tick=False)
async def test_an_item_linked_already_is_in_the_run_once(world: _World) -> None:
    """A linked item of a type with sources is not listed twice."""
    (item,) = await world.typed(ALICE)
    await world.repos.links.add(
        EnrichmentLink.create(ALICE, item, "tmdb", "movie", "1", {})
    )

    assert await world.schedule() == 1
    assert (await world.runs())[0].item_ids == (item,)


@time_machine.travel(NOW, tick=False)
async def test_a_person_who_left_the_check_has_no_unlinked_items_checked(
    world: _World,
) -> None:
    """The opt-out covers finding links too."""
    await world.typed(ALICE)
    world.preferences.off.add(ALICE)

    assert await world.schedule() == 0


@time_machine.travel(NOW, tick=False)
async def test_each_person_with_linked_items_also_gets_a_scan_over_them(
    world: _World,
) -> None:
    """The same pass queues the scan for gaps and missing connections."""
    mine = await world.link(ALICE, 2)
    yours = await world.link(BOB)

    await world.schedule()

    scans = {run.owner_id: run for run in await world.scans()}
    assert set(scans[ALICE].item_ids) == set(mine)
    assert scans[BOB].item_ids == tuple(yours)
    assert world.queued == 4
    assert world.jobs.requests == [(ENRICHMENT_QUEUE_JOB, SYSTEM_ACTOR.id)]


@time_machine.travel(NOW, tick=False)
async def test_a_scan_covers_only_linked_items_not_ones_waiting_to_be_linked(
    world: _World,
) -> None:
    """A scan reads a matched record's page, so an item with no link has none."""
    await world.typed(ALICE, 2)

    await world.schedule()

    assert await world.scans() == []


@time_machine.travel(NOW, tick=False)
async def test_items_a_scan_covered_lately_are_left_for_the_next_one(
    world: _World,
) -> None:
    """A big collection is covered across passes, a scan at a time."""
    scanned, due = await world.link(ALICE), await world.link(ALICE)
    await world.checked(ALICE, scanned, RunKind.SCAN)

    await world.schedule()

    (new,) = [run for run in await world.scans() if set(run.item_ids) == set(due)]
    assert new.item_ids == tuple(due)
    assert len(await world.scans()) == 2


@time_machine.travel(NOW, tick=False)
async def test_a_fill_run_does_not_cover_a_scan_nor_the_other_way_round(
    world: _World,
) -> None:
    """Each kind of run keeps its own record of what it has covered."""
    items = await world.link(ALICE)
    await world.checked(ALICE, items)

    await world.schedule()

    assert [run.item_ids for run in await world.scans()] == [tuple(items)]
    assert len(await world.runs()) == 1


@time_machine.travel(NOW, tick=False)
async def test_a_scan_holds_at_most_a_runs_items_and_skips_the_ones_who_opted_out(
    world: _World,
) -> None:
    """The cap and the person's switch apply as they do to the fill run."""
    items = await world.link(ALICE, MAX_RUN_ITEMS + 5)
    await world.link(BOB)
    world.preferences.off.add(BOB)

    await world.schedule()

    (scan,) = await world.scans()
    assert scan.owner_id == ALICE
    assert scan.item_ids == tuple(sorted(items))[:MAX_RUN_ITEMS]


@time_machine.travel(NOW, tick=False)
async def test_a_pass_says_what_it_queued(world: _World) -> None:
    """People and items per kind; a scan covers the linked items only."""
    await world.link(ALICE, 2)
    await world.link(BOB)
    await world.typed(BOB)

    await world.schedule()

    assert world.check.fills == QueuedRuns(people=2, items=4)
    assert world.check.scans == QueuedRuns(people=2, items=3)
    assert world.check.queued == 4
    assert world.check.checked_lately == 0
    assert world.check.next_due is None


async def test_a_pass_says_what_it_left_for_being_checked_lately_and_when_it_is_due(
    world: _World,
) -> None:
    """The first of them to come due is named, a window after its last check."""
    older, newer = await world.link(ALICE), await world.link(ALICE)
    with time_machine.travel(NOW - timedelta(days=3), tick=False):
        await world.checked(ALICE, older)
    with time_machine.travel(NOW - timedelta(days=1), tick=False):
        await world.checked(ALICE, older + newer)

    with time_machine.travel(NOW, tick=False):
        await world.schedule()

    assert world.check.fills == QueuedRuns()
    assert world.check.checked_lately == 2
    assert world.check.next_due == NOW - timedelta(days=1) + CHECKED_WITHIN


@time_machine.travel(NOW, tick=False)
async def test_every_item_checks_items_however_lately_they_were_checked(
    world: _World,
) -> None:
    """A run by hand is not hidden by the window."""
    items = await world.link(ALICE, 2)
    await world.checked(ALICE, items)
    await world.checked(ALICE, items, RunKind.SCAN)

    assert await world.schedule(every_item=True) == 1

    assert world.check.fills == QueuedRuns(people=1, items=2)
    assert world.check.checked_lately == 0


@time_machine.travel(NOW, tick=False)
async def test_a_pass_says_what_waits_past_a_runs_limit_and_who_turned_it_off(
    world: _World,
) -> None:
    """Items past the limit wait; a person who turned it off is counted once."""
    await world.link(ALICE, MAX_RUN_ITEMS + 5)
    await world.link(BOB)
    world.preferences.off.add(BOB)

    await world.schedule()

    assert world.check.fills == QueuedRuns(people=1, items=MAX_RUN_ITEMS)
    assert world.check.held_over == 5
    assert world.check.turned_off == 1


@time_machine.travel(NOW, tick=False)
async def test_runs_the_pass_queues_are_marked_as_scheduled(world: _World) -> None:
    """So a person can tell them from their own."""
    await world.link(ALICE)

    await world.schedule()

    runs = [*await world.runs(), *await world.scans()]
    assert runs
    assert all(run.scheduled for run in runs)


@time_machine.travel(NOW, tick=False)
async def test_items_a_run_still_holds_are_not_queued_again_even_by_hand(
    world: _World,
) -> None:
    """Pressing Run now twice does not ask the sources twice."""
    held, free = await world.link(ALICE), await world.link(ALICE)
    await world.waiting(ALICE, held)

    await world.schedule(every_item=True)

    (queued,) = [run for run in await world.runs() if run.scheduled]
    assert queued.item_ids == tuple(free)
    assert world.check.in_a_run == 1


async def test_items_checked_least_lately_go_first_so_a_pass_by_hand_moves_on(
    world: _World,
) -> None:
    """Items past a run's limit are first in the next pass."""
    items = await world.link(ALICE, 3)
    with time_machine.travel(NOW - timedelta(days=2), tick=False):
        await world.checked(ALICE, items[:1])
    with time_machine.travel(NOW - timedelta(days=1), tick=False):
        await world.checked(ALICE, items[1:2])

    with time_machine.travel(NOW, tick=False):
        await world.schedule(every_item=True)

    newest = max(await world.runs(), key=lambda run: run.created_at)
    assert newest.item_ids == (items[2], items[0], items[1])


@time_machine.travel(NOW, tick=False)
async def test_a_person_who_has_it_fill_in_gets_an_enrich_run_over_linked_items(
    world: _World,
) -> None:
    """Their unlinked items stay in a fill run, to be linked; others are as before."""
    world.preferences.fill.add(ALICE)
    mine = await world.link(ALICE, 2)
    unlinked = await world.typed(ALICE)
    yours = await world.link(BOB)

    await world.schedule()

    [enrich] = await world.runs(RunKind.ENRICH)
    assert (enrich.owner_id, set(enrich.item_ids)) == (ALICE, set(mine))
    assert enrich.scheduled is True
    fills = {run.owner_id: run.item_ids for run in await world.runs()}
    assert fills == {ALICE: tuple(unlinked), BOB: tuple(yours)}
    assert (world.check.enriches.people, world.check.enriches.items) == (1, 2)
    assert world.check.queued == 5  # two fill runs, one enrich run and two scans


@time_machine.travel(NOW, tick=False)
async def test_one_with_only_linked_items_gets_no_fill_run(world: _World) -> None:
    """Everything they have is enriched."""
    world.preferences.fill.add(ALICE)
    await world.link(ALICE)

    await world.schedule()

    assert len(await world.runs(RunKind.ENRICH)) == 1
    assert await world.runs() == []


@time_machine.travel(NOW, tick=False)
async def test_one_with_only_unlinked_items_gets_no_enrich_run(world: _World) -> None:
    """There is nothing linked to fill from yet."""
    world.preferences.fill.add(ALICE)
    await world.typed(ALICE)

    await world.schedule()

    assert await world.runs(RunKind.ENRICH) == []
    assert len(await world.runs()) == 1


@time_machine.travel(NOW, tick=False)
async def test_items_an_enrich_run_covered_lately_are_left_for_later(
    world: _World,
) -> None:
    """A scheduled enrich run checked them as much as a fill run would have."""
    world.preferences.fill.add(ALICE)
    items = await world.link(ALICE)
    await world.checked(ALICE, items, RunKind.ENRICH, scheduled=True)

    await world.schedule()

    assert len(await world.runs(RunKind.ENRICH)) == 1
    assert world.check.checked_lately == 1


@time_machine.travel(NOW, tick=False)
async def test_an_enrich_run_started_by_hand_is_no_check(world: _World) -> None:
    """It leaves unlinked items alone, so the night's fill run still links them."""
    unlinked = await world.typed(BOB)
    await world.checked(BOB, unlinked, RunKind.ENRICH)

    await world.schedule()

    (run,) = await world.runs()
    assert run.item_ids == tuple(unlinked)
    assert world.check.checked_lately == 0


@time_machine.travel(NOW, tick=False)
async def test_filling_by_itself_shares_the_one_limit_a_person_has_a_pass(
    world: _World,
) -> None:
    """The enrich run takes its share first; the fill run gets only what is left."""
    world.preferences.fill.add(ALICE)
    linked = await world.link(ALICE, MAX_RUN_ITEMS - 2)
    await world.typed(ALICE, 5)

    await world.schedule()

    (enrich,) = await world.runs(RunKind.ENRICH)
    (fill,) = await world.runs()
    assert enrich.item_ids == tuple(sorted(linked))
    assert len(fill.item_ids) == 2
    assert world.check.held_over == 3


@time_machine.travel(NOW, tick=False)
async def test_a_full_enrich_run_leaves_no_room_for_a_fill_run(world: _World) -> None:
    """Every unlinked item waits for the next pass."""
    world.preferences.fill.add(ALICE)
    await world.link(ALICE, MAX_RUN_ITEMS + 1)
    await world.typed(ALICE, 2)

    await world.schedule()

    assert await world.runs() == []
    assert world.check.held_over == 3
