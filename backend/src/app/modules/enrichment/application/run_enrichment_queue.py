"""Work the enrichment queue: each waiting run in turn, a short slice at a time."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, ClassVar, Final

import structlog

from app.modules.enrichment.application.enrich_now import (
    EnrichNowCommand,
    EnrichOutcome,
)
from app.modules.enrichment.application.enrichment_runs import ENRICHMENT_QUEUE_JOB
from app.modules.enrichment.domain.enrichment_run import (
    EnrichmentRun,
    EnrichmentRunStatus,
    FillField,
    ItemResult,
    MadeLink,
    RunKind,
)
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    SourceStoppedAnsweringError,
)
from app.shared_kernel.access import Access, System
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.cqrs import UseCase
from app.shared_kernel.progress import failure_reason

if TYPE_CHECKING:
    import uuid
    from collections.abc import Awaitable, Callable

    from app.modules.enrichment.application.auto_link_item import ItemLinkOutcome
    from app.modules.enrichment.application.enrich_now import EnrichNowResult
    from app.modules.enrichment.application.scan_item_for_gaps import ItemScanOutcome
    from app.modules.enrichment.ports.run_actors import RunActors
    from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.job_queue import JobQueue

logger = structlog.get_logger()

# How long one run is worked before the others get a turn, and the job ends so that
# other work sharing the worker is not held up.
SLICE: Final = timedelta(minutes=1)
# A source asking for longer than this is not sat out: the item goes to review.
MAX_ITEM_WAIT: Final = 60
_TRIES: Final = 3
# Seconds to leave a source that did not answer an enrich, longer each time.
_ENRICH_WAIT: Final = 5
_OWNER_GONE: Final = "The account that started this run can no longer link items."
_ITEM_GONE: Final = "This item is no longer there."
_SOURCE_STOPPED: Final = (
    "A source stopped answering part way, so nothing was written. Try again."
)


@dataclass(kw_only=True)
class RunEnrichmentQueueCommand:
    """Request to work the queue for one slice."""


class RunEnrichmentQueue(UseCase[RunEnrichmentQueueCommand, int]):
    """Work waiting runs for one slice, then ask for the job again if any wait.

    The run waiting longest goes first and rejoins the back of the queue, so people
    take turns. Each item is linked as the run's owner, capped as the token that
    started it, in transactions of its own. A run left running by a restart is taken
    up from the item it had reached. Returns how many items were worked.
    """

    access: ClassVar[Access] = System()

    def __init__(
        self,
        uow: Callable[[], EnrichmentUnitOfWork],
        guard: AccessGuard,
        actors: RunActors,
        link: Callable[[uuid.UUID, Actor], Awaitable[ItemLinkOutcome]],
        plan_fill: Callable[[uuid.UUID, Actor], Awaitable[tuple[FillField, ...]]],
        scan: Callable[[uuid.UUID, Actor], Awaitable[ItemScanOutcome]],
        enrich: Callable[[EnrichNowCommand, Actor], Awaitable[EnrichNowResult]],
        jobs: JobQueue,
        *,
        pause: Callable[[float], Awaitable[None]],
    ) -> None:
        """Initialise with fresh units of work, how to link an item and to wait.

        `plan_fill` gives the item fields a review of the item's sources would write
        by default, writing nothing; a fill run asks it once an item is linked.
        `enrich` fills an item's empty fields at once, as Enrich does; an enrich run
        asks it, without linking, for each item already linked.
        """
        self._uow = uow
        self._guard = guard
        self._actors = actors
        self._link = link
        self._plan_fill = plan_fill
        self._scan = scan
        self._enrich = enrich
        self._jobs = jobs
        self._pause = pause

    async def _handle(self, request: RunEnrichmentQueueCommand, actor: Actor) -> int:
        """Work until the slice is spent or nothing waits."""
        until = datetime.now(UTC) + SLICE
        worked = 0
        while (run := await self._take_next()) is not None:
            worked += await self._work(run, until)
            if datetime.now(UTC) >= until:
                break
        if waiting := await self._waiting():
            await self._jobs.request(
                ENRICHMENT_QUEUE_JOB, requested_by=waiting[0].owner_id or actor.id
            )
        return worked

    async def _waiting(self) -> list[EnrichmentRun]:
        uow = self._uow()
        async with uow as repos:
            return await repos.runs.list_waiting()

    async def _take_next(self) -> EnrichmentRun | None:
        waiting = await self._waiting()
        if not waiting:
            return None
        return await self._change(waiting[0].id, lambda r: r.start(datetime.now(UTC)))

    async def _change(
        self, run_id: uuid.UUID, change: Callable[[EnrichmentRun], None]
    ) -> EnrichmentRun | None:
        """Read the run afresh, change it and commit: the person may have too."""
        uow = self._uow()
        async with uow as repos:
            run = await repos.runs.get(
                run_id, scope=ContentFilter.everyone(), for_update=True
            )
            if run is None:
                return None
            change(run)
            await repos.runs.save(run)
            await uow.commit()
        return run

    async def _work(self, run: EnrichmentRun, until: datetime) -> int:
        """Work items until the run ends, is stopped or has had its slice."""
        owner = (
            None
            if run.owner_id is None
            else await self._actors.actor_for(run.owner_id, run.grants)
        )
        if owner is None:
            await self._change(run.id, lambda r: r.fail(_OWNER_GONE, datetime.now(UTC)))
            return 0
        worked = 0
        current: EnrichmentRun | None = run
        while current and current.status is EnrichmentRunStatus.RUNNING:
            item = current.next_item
            if item is None:
                await self._change(run.id, lambda r: r.finish(datetime.now(UTC)))
                break
            if worked and datetime.now(UTC) >= until:
                await self._change(run.id, lambda r: r.yield_turn())
                break
            result = await self._item(item, owner, current)
            worked += 1
            current = await self._change(
                run.id, partial(EnrichmentRun.record, result=result)
            )
        return worked

    async def _item(
        self, item_id: uuid.UUID, owner: Actor, run: EnrichmentRun
    ) -> ItemResult:
        """Do the run's kind of work to one item."""
        if run.kind is RunKind.SCAN:
            return await self._scan_item(item_id, owner)
        if run.kind is RunKind.ENRICH:
            return await self._enrich_item(item_id, owner, run)
        return await self._link_item(item_id, owner, run.kind)

    async def _link_item(
        self, item_id: uuid.UUID, owner: Actor, kind: RunKind
    ) -> ItemResult:
        """Link one item, waiting briefly for a busy source and trying again.

        A fill run then reads what its sources would put in the item, as the review
        does, and keeps only the names of those fields: nothing is written.
        """
        linked: list[MadeLink] = []
        attempt = 0
        while True:
            attempt += 1
            try:
                outcome = await self._link(item_id, owner)
            except ItemNotFoundError:
                return _unworked(item_id, linked, _ITEM_GONE)
            except Exception as error:
                logger.warning(
                    "enrichment item failed",
                    item_id=item_id,
                    error=type(error).__name__,
                )
                return _unworked(item_id, linked, failure_reason(error))
            linked.extend(
                MadeLink(
                    link_id=made.link_id,
                    provider=made.provider,
                    external_id=made.external_id,
                    title=made.title,
                    made_at=datetime.now(UTC),
                    because=made.because,
                )
                for made in outcome.linked
            )
            wait = outcome.wait
            if wait is None or wait > MAX_ITEM_WAIT or attempt == _TRIES:
                break
            await self._pause(wait)
        fill: tuple[FillField, ...] = ()
        failed = outcome.failed
        if kind is RunKind.FILL:
            try:
                fill = await self._plan_fill(item_id, owner)
            except Exception as error:
                logger.warning(
                    "enrichment fill failed",
                    item_id=item_id,
                    error=type(error).__name__,
                )
                failed = (*failed, ("", failure_reason(error)))
        return ItemResult(
            item_id=item_id,
            linked=tuple(linked),
            choose=outcome.choose,
            failed=failed,
            fill=fill,
        )

    async def _enrich_item(
        self, item_id: uuid.UUID, owner: Actor, run: EnrichmentRun
    ) -> ItemResult:
        """Fill one linked item's empty fields at once; one with no link is left.

        A scheduled run links the item first, as the fill run it stands in for would,
        so a source that has come to agree on the item is filled from too.
        """
        first = (
            await self._link_item(item_id, owner, RunKind.LINK)
            if run.scheduled
            else ItemResult(item_id=item_id)
        )
        async with self._uow() as repos:
            links = await repos.links.list_for_item(
                item_id, scope=self._guard.scope_for(owner)
            )
        if not links:
            return replace(first, unlinked=True)
        done = await self._enriched(item_id, owner, run.id)
        return replace(
            done,
            linked=first.linked,
            choose=first.choose,
            failed=(*first.failed, *done.failed),
        )

    async def _enriched(
        self, item_id: uuid.UUID, owner: Actor, run_id: uuid.UUID
    ) -> ItemResult:
        """Fill the item, trying again after a pause while a source does not answer."""
        # A run keeps no pictures: a cover is a person's to choose, item by item.
        command = EnrichNowCommand(
            item_id=item_id, link=False, run_id=run_id, cover=False
        )
        written: list[str] = []
        attempt = 0
        while True:
            attempt += 1
            try:
                enriched = await self._enrich(command, owner)
            except ItemNotFoundError:
                return _unworked(item_id, [], _ITEM_GONE)
            except SourceStoppedAnsweringError:
                # The run chose only what its sources had just offered.
                return _unworked(item_id, [], _SOURCE_STOPPED)
            except Exception as error:
                logger.warning(
                    "enrich run item failed",
                    item_id=item_id,
                    error=type(error).__name__,
                )
                return _unworked(item_id, [], failure_reason(error))
            # What one go wrote is kept: the next fills only what is still empty.
            written.extend(f for f in enriched.applied if f not in written)
            if not enriched.unanswered or attempt == _TRIES:
                break
            await self._pause(_ENRICH_WAIT * attempt)
        # A busy or down source is worth trying again, so the item waits for its person
        # rather than counting as having nothing to fill; so does one no source served.
        failed = tuple(
            (enriched.unanswered or enriched.review).items()
            if enriched.unanswered or enriched.outcome is EnrichOutcome.NEEDS_REVIEW
            else ()
        )
        return ItemResult(
            item_id=item_id,
            written=tuple(written),
            differs=tuple(enriched.skipped),
            failed=failed,
        )

    async def _scan_item(self, item_id: uuid.UUID, owner: Actor) -> ItemResult:
        """Look for gaps around one item, waiting briefly for a busy source."""
        attempt = 0
        while True:
            attempt += 1
            try:
                outcome = await self._scan(item_id, owner)
            except ItemNotFoundError:
                return _unworked(item_id, [], _ITEM_GONE)
            except Exception as error:
                logger.warning(
                    "collection scan failed",
                    item_id=item_id,
                    error=type(error).__name__,
                )
                return _unworked(item_id, [], failure_reason(error))
            wait = outcome.wait
            if wait is None or wait > MAX_ITEM_WAIT or attempt == _TRIES:
                return ItemResult(
                    item_id=item_id, failed=outcome.failed, found=outcome.found
                )
            await self._pause(wait)


def _unworked(item_id: uuid.UUID, linked: list[MadeLink], reason: str) -> ItemResult:
    return ItemResult(item_id=item_id, linked=tuple(linked), failed=(("", reason),))
