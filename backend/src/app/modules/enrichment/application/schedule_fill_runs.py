"""Queue a fill run and a scan for each person whose items are due a check."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, ClassVar, Final

from app.modules.enrichment.application.enrichment_runs import ENRICHMENT_QUEUE_JOB
from app.modules.enrichment.application.setting_keys import (
    SCHEDULED_CHECK,
    SCHEDULED_FILL,
)
from app.modules.enrichment.domain.enrichment_run import (
    MAX_RUN_ITEMS,
    EnrichmentRun,
    RunKind,
)

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import (
    EnrichmentRepos,
    EnrichmentUnitOfWork,
)
from app.shared_kernel.access import Access, System
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.job_queue import JobQueue
    from app.shared_kernel.settings import SettingsReader

# An item a fill run covered within this long is left for a later pass, so a schedule
# that runs more often than this does not check the same items again. A day under a
# week, so a weekly schedule that is a little late one time still finds them due.
CHECKED_WITHIN: Final = timedelta(days=6)
_NEVER: Final = datetime.min.replace(tzinfo=UTC)


@dataclass(kw_only=True)
class ScheduleFillRunsCommand:
    """Request to queue the fill runs that are due.

    `every_item` takes every item with sources, however lately it was checked: an
    administrator's run by hand, where the window would only hide what was asked for.
    """

    every_item: bool = False


@dataclass(kw_only=True, frozen=True)
class QueuedRuns:
    """The runs of one kind a pass queued: one per person."""

    people: int = 0
    items: int = 0


@dataclass(kw_only=True, frozen=True)
class ScheduledCheck:
    """What a pass queued, and what it left and why.

    `checked_lately` counts the items a fill run covered within `CHECKED_WITHIN`, and
    `next_due` is when the first of them is due again; `in_a_run` the items a fill run
    not yet worked already holds. `held_over` counts the items
    past a run's limit, left for the next pass; `turned_off` the people who had items
    due but have turned the check off.
    """

    fills: QueuedRuns = QueuedRuns()
    enriches: QueuedRuns = QueuedRuns()
    scans: QueuedRuns = QueuedRuns()
    checked_lately: int = 0
    next_due: datetime | None = None
    in_a_run: int = 0
    held_over: int = 0
    turned_off: int = 0

    @property
    def queued(self) -> int:
        """How many runs were queued."""
        return self.fills.people + self.enriches.people + self.scans.people


@dataclass(kw_only=True)
class _Due:
    """Each person's items due a run of one kind, and what was left out."""

    items: dict[uuid.UUID, list[uuid.UUID]]
    # When each item left out for being checked lately was last checked.
    lately: dict[tuple[uuid.UUID, uuid.UUID], datetime]
    # Items left out because a run not yet worked holds them.
    in_a_run: set[tuple[uuid.UUID, uuid.UUID]]
    turned_off: set[uuid.UUID]
    # Items left for the next pass beyond those a run's limit already leaves.
    held: int = 0


class ScheduleFillRuns(
    CommandHandler[EnrichmentUnitOfWork, ScheduleFillRunsCommand, ScheduledCheck]
):
    """Queue one fill run and one scan per person over their items not checked lately.

    A scheduled run is the same fill run a person starts. Each item is first linked
    wherever a shared id leaves no doubt, so an item not yet linked is linked when an
    id in its fields proves the record; then the run reads what the sources would put
    in it and lists that for them. Linking is all it writes: the fields stay as they
    are until the person ticks them. Linked items come first, then items of types that
    have sources but no link yet. Each person gets at most `MAX_RUN_ITEMS` items a
    pass, whatever runs they are shared between, the rest waiting for the next. A
    person who has turned the check off in their preferences is left out.

    The same pass queues a scan over each person's linked items (the gaps and missing
    connections it finds are listed apart from what waits for them), skipping items a
    scan covered lately, so a collection larger than a run is covered across several
    passes. Returns what was queued and what was left (`ScheduledCheck`).

    A person who has asked for the check to fill in by itself (#1791) gets an enrich
    run over their linked items instead: their empty fields are written at once, as
    Enrich does, and a differing value still waits for them. Their unlinked items stay
    in a fill run, so they are still linked where that is certain.
    """

    access: ClassVar[Access] = System()

    def __init__(
        self,
        uow: EnrichmentUnitOfWork,
        guard: AccessGuard,
        jobs: JobQueue,
        settings: SettingsReader,
        item_types: ItemTypes,
    ) -> None:
        super().__init__(uow, guard)
        self._jobs = jobs
        self._settings = settings
        self._item_types = item_types

    async def _handle(
        self, command: ScheduleFillRunsCommand, actor: Actor
    ) -> ScheduledCheck:
        """Store a run for each person with items due, then ask for the queue's job."""
        async with self._uow as repos:
            linked = await repos.links.list_linked_items(scope=ContentFilter.everyone())
            # The ones with a source to ask but no link yet, behind the linked ones.
            fills = [*linked, *await self._unlinked(repos, linked)]
            # An item an enrich run covered was checked as much as by a fill run.
            fill_due = await self._due(
                repos, (RunKind.FILL, RunKind.ENRICH), fills, command.every_item
            )
            enrich_due = await self._filled_by_itself(fill_due, set(linked))
            scan_due = await self._due(
                repos, (RunKind.SCAN,), linked, command.every_item
            )
            for kind, due in (
                (RunKind.FILL, fill_due),
                (RunKind.ENRICH, enrich_due),
                (RunKind.SCAN, scan_due),
            ):
                for owner_id, items in due.items.items():
                    run = EnrichmentRun.create(
                        owner_id,
                        kind,
                        items[:MAX_RUN_ITEMS],
                        grants=None,
                        scheduled=True,
                    )
                    await repos.runs.add(run)
            await self._uow.commit()
        check = ScheduledCheck(
            fills=_queued(fill_due),
            enriches=_queued(enrich_due),
            scans=_queued(scan_due),
            checked_lately=len(fill_due.lately),
            next_due=(
                min(fill_due.lately.values()) + CHECKED_WITHIN
                if fill_due.lately
                else None
            ),
            in_a_run=len(fill_due.in_a_run),
            held_over=sum(
                max(len(items) - MAX_RUN_ITEMS, 0)
                for due in (fill_due, enrich_due)
                for items in due.items.values()
            )
            + enrich_due.held,
            turned_off=len(fill_due.turned_off | scan_due.turned_off),
        )
        if check.queued:
            # After the commit, so the job finds them.
            await self._jobs.request(ENRICHMENT_QUEUE_JOB, requested_by=actor.id)
        return check

    async def _filled_by_itself(
        self, fill_due: _Due, linked: set[tuple[uuid.UUID, uuid.UUID]]
    ) -> _Due:
        """Move the linked items of each person who has the check fill in by itself.

        They leave `fill_due` for an enrich run of their own, in the same order. The
        two runs share the one limit a person has a pass, the enrich run first, so the
        sources are asked no more for them than before; the rest wait.
        """
        moved: dict[uuid.UUID, list[uuid.UUID]] = {}
        held = 0
        for owner_id, items in list(fill_due.items.items()):
            if not await self._settings.get(SCHEDULED_FILL, user_id=owner_id):
                continue
            mine = [item for item in items if (owner_id, item) in linked]
            if not mine:
                continue
            moved[owner_id] = mine
            rest = [item for item in items if (owner_id, item) not in linked]
            room = max(MAX_RUN_ITEMS - len(mine), 0)
            held += max(len(rest) - room, 0)
            if rest[:room]:
                fill_due.items[owner_id] = rest[:room]
            else:
                del fill_due.items[owner_id]
        return _Due(items=moved, lately={}, in_a_run=set(), turned_off=set(), held=held)

    async def _due(
        self,
        repos: EnrichmentRepos,
        kinds: tuple[RunKind, ...],
        candidates: list[tuple[uuid.UUID, uuid.UUID]],
        every_item: bool,
    ) -> _Due:
        """Each person's items no run of `kinds` has covered lately, oldest first.

        An item such a run not yet worked holds is always left out, so pressing Run
        now twice does not ask the sources twice. One covered within `CHECKED_WITHIN` is
        left out unless `every_item`. The rest go least lately checked first, so items
        past a run's limit come first in the next pass. People who have opted out are
        left out.
        """
        last, held = await _history(repos, kinds)
        since = datetime.now(UTC) - CHECKED_WITHIN
        due: dict[uuid.UUID, list[uuid.UUID]] = {}
        lately: dict[tuple[uuid.UUID, uuid.UUID], datetime] = {}
        in_a_run: set[tuple[uuid.UUID, uuid.UUID]] = set()
        for owner_id, item_id in candidates:
            key = (owner_id, item_id)
            if key in held:
                in_a_run.add(key)
            elif not every_item and last.get(key, _NEVER) >= since:
                lately[key] = last[key]
            else:
                due.setdefault(owner_id, []).append(item_id)
        for owner_id, items in due.items():
            # Stable, so items never checked keep their order: linked ones first.
            items.sort(key=lambda item_id: last.get((owner_id, item_id), _NEVER))
        people = {owner_id for owner_id, _ in candidates}
        wanted = {
            owner_id
            for owner_id in people
            if await self._settings.get(SCHEDULED_CHECK, user_id=owner_id)
        }
        return _Due(
            items={o: items for o, items in due.items() if o in wanted},
            lately={key: at for key, at in lately.items() if key[0] in wanted},
            in_a_run={key for key in in_a_run if key[0] in wanted},
            turned_off={o for o in due if o not in wanted},
        )

    async def _unlinked(
        self, repos: EnrichmentRepos, linked: list[tuple[uuid.UUID, uuid.UUID]]
    ) -> list[tuple[uuid.UUID, uuid.UUID]]:
        """Items of the types that have sources which hold no link yet."""
        sourced = {
            source.type_id
            for source in await repos.type_sources.list_all(
                scope=ContentFilter.everyone()
            )
        }
        if not sourced:
            return []
        have = set(linked)
        return [
            pair
            for pair in await self._item_types.owned_items_of(
                sourced, scope=ContentFilter.everyone()
            )
            if pair not in have
        ]


def _queued(due: _Due) -> QueuedRuns:
    """The runs queued for `due`: one a person, each up to a run's limit."""
    return QueuedRuns(
        people=len(due.items),
        items=sum(min(len(items), MAX_RUN_ITEMS) for items in due.items.values()),
    )


async def _history(
    repos: EnrichmentRepos, kinds: tuple[RunKind, ...]
) -> tuple[
    dict[tuple[uuid.UUID, uuid.UUID], datetime], set[tuple[uuid.UUID, uuid.UUID]]
]:
    """When each person's item was last in a run of `kinds`, and which a run holds.

    A run holds its items until it is over: queuing them again would ask twice.
    """
    last: dict[tuple[uuid.UUID, uuid.UUID], datetime] = {}
    held: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for run in await repos.runs.list_for_owner(scope=ContentFilter.everyone()):
        if run.kind not in kinds or not run.owner_id:
            continue
        if run.kind is RunKind.ENRICH and not run.scheduled:
            # One started by hand leaves unlinked items alone, so it is no check.
            continue
        for item_id in run.item_ids:
            key = (run.owner_id, item_id)
            last[key] = max(last.get(key, run.created_at), run.created_at)
            if not run.is_over:
                held.add(key)
    return last, held
