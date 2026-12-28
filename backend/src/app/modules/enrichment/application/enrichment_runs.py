"""Starting, reading, steering and undoing runs in the enrichment queue.

The work itself is `run_enrichment_queue`, which the `enrichment.queue` job runs.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar, Final

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.record_link_history import record_link
from app.modules.enrichment.domain import link_history
from app.modules.enrichment.domain.enrichment_run import EnrichmentRun, RunKind
from app.modules.enrichment.domain.errors import RunNotFoundError
from app.modules.enrichment.domain.link_history import Origin
from app.modules.enrichment.ports.unit_of_work import (
    EnrichmentRepos,
    EnrichmentUnitOfWork,
)
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler, QueryHandler
from app.shared_kernel.paging import (
    Page,
    PagedQuery,
    SortOrder,
    page_rows,
    timestamp_value,
)

if TYPE_CHECKING:
    from app.modules.enrichment.ports.run_writes import RunWrites
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.job_queue import JobQueue

ENRICHMENT_QUEUE_JOB: Final = "enrichment.queue"
_READ: Final = Content(EnrichmentPermission.SOURCE_READ)
_WRITE: Final = Content(EnrichmentPermission.SOURCE_WRITE)


@dataclass(kw_only=True)
class StartEnrichmentRunCommand:
    """Request to queue a kind of work over some items."""

    kind: RunKind
    item_ids: tuple[uuid.UUID, ...]


@dataclass(kw_only=True)
class EnrichmentRunCommand:
    """Request naming one run."""

    run_id: uuid.UUID


@dataclass(kw_only=True)
class DismissRunItemCommand:
    """Request to take one item off a run's review list."""

    run_id: uuid.UUID
    item_id: uuid.UUID


async def owned_run(
    repos: EnrichmentRepos, run_id: uuid.UUID, scope: ContentFilter
) -> EnrichmentRun:
    """Return the person's run, locked for a change, or raise `RunNotFoundError`."""
    run = await repos.runs.get(run_id, scope=scope, for_update=True)
    if run is None:
        msg = f"Run {run_id} not found."
        raise RunNotFoundError(msg)
    return run


class StartEnrichmentRun(
    CommandHandler[EnrichmentUnitOfWork, StartEnrichmentRunCommand, EnrichmentRun]
):
    """Queue a run and ask the worker for the queue's job.

    Items are checked as each is worked, so one that cannot be seen is reported
    there. Starting the run is the person's confirmation of what it does.
    """

    access: ClassVar[Access] = _WRITE

    def __init__(
        self, uow: EnrichmentUnitOfWork, guard: AccessGuard, jobs: JobQueue
    ) -> None:
        super().__init__(uow, guard)
        self._jobs = jobs

    async def _handle(
        self, command: StartEnrichmentRunCommand, actor: Actor
    ) -> EnrichmentRun:
        """Store the run, then ask for the job."""
        run = EnrichmentRun.create(
            actor.id, command.kind, command.item_ids, grants=actor.grants
        )
        async with self._uow as repos:
            await repos.runs.add(run)
            await self._uow.commit()
        # After the commit, so the job finds it.
        await self._jobs.request(ENRICHMENT_QUEUE_JOB, requested_by=actor.id)
        return run


class GetEnrichmentRun(
    QueryHandler[EnrichmentRepos, EnrichmentRunCommand, EnrichmentRun]
):
    """Read a run: how far it has got and what became of each item."""

    access: ClassVar[Access] = _READ

    async def _handle(self, query: EnrichmentRunCommand, actor: Actor) -> EnrichmentRun:
        """Return the person's run."""
        run = await self._repos.runs.get(query.run_id, scope=self.scope(actor))
        if run is None:
            msg = f"Run {query.run_id} not found."
            raise RunNotFoundError(msg)
        return run


class EnrichmentRunSort(StrEnum):
    """What a person's runs can be sorted by."""

    CREATED_AT = "created_at"


@dataclass(kw_only=True)
class ListEnrichmentRunsQuery(PagedQuery[EnrichmentRunSort]):
    """The person's runs, newest first unless told."""

    order: SortOrder = SortOrder.DESC


class ListEnrichmentRuns(
    QueryHandler[EnrichmentRepos, ListEnrichmentRunsQuery, Page[EnrichmentRun]]
):
    """Return a page of the person's runs."""

    access: ClassVar[Access] = _READ

    async def _handle(
        self, query: ListEnrichmentRunsQuery, actor: Actor
    ) -> Page[EnrichmentRun]:
        """Read the runs and take one page."""
        runs = await self._repos.runs.list_for_owner(scope=self.scope(actor))
        return page_rows(
            runs,
            query.page_request(EnrichmentRunSort.CREATED_AT),
            id_of=lambda run: run.id,
            values={
                EnrichmentRunSort.CREATED_AT: lambda r: timestamp_value(r.created_at)
            },
        )


class PauseEnrichmentRun(
    CommandHandler[EnrichmentUnitOfWork, EnrichmentRunCommand, EnrichmentRun]
):
    """Stop a run after the item in hand, until it is resumed."""

    access: ClassVar[Access] = _WRITE

    async def _handle(
        self, command: EnrichmentRunCommand, actor: Actor
    ) -> EnrichmentRun:
        """Pause and commit."""
        async with self._uow as repos:
            run = await owned_run(repos, command.run_id, self.scope(actor))
            run.pause()
            await repos.runs.save(run)
            await self._uow.commit()
        return run


class ResumeEnrichmentRun(
    CommandHandler[EnrichmentUnitOfWork, EnrichmentRunCommand, EnrichmentRun]
):
    """Queue a paused run again and ask the worker for the job."""

    access: ClassVar[Access] = _WRITE

    def __init__(
        self, uow: EnrichmentUnitOfWork, guard: AccessGuard, jobs: JobQueue
    ) -> None:
        super().__init__(uow, guard)
        self._jobs = jobs

    async def _handle(
        self, command: EnrichmentRunCommand, actor: Actor
    ) -> EnrichmentRun:
        """Resume, commit, then ask for the job."""
        async with self._uow as repos:
            run = await owned_run(repos, command.run_id, self.scope(actor))
            run.resume()
            await repos.runs.save(run)
            await self._uow.commit()
        await self._jobs.request(ENRICHMENT_QUEUE_JOB, requested_by=actor.id)
        return run


class CancelEnrichmentRun(
    CommandHandler[EnrichmentUnitOfWork, EnrichmentRunCommand, EnrichmentRun]
):
    """End a run after the item in hand, keeping what it did."""

    access: ClassVar[Access] = _WRITE

    async def _handle(
        self, command: EnrichmentRunCommand, actor: Actor
    ) -> EnrichmentRun:
        """Cancel and commit."""
        async with self._uow as repos:
            run = await owned_run(repos, command.run_id, self.scope(actor))
            run.cancel(datetime.now(UTC))
            await repos.runs.save(run)
            await self._uow.commit()
        return run


class DismissRunItem(
    CommandHandler[EnrichmentUnitOfWork, DismissRunItemCommand, EnrichmentRun]
):
    """Take an item off a run's review list."""

    access: ClassVar[Access] = _WRITE

    async def _handle(
        self, command: DismissRunItemCommand, actor: Actor
    ) -> EnrichmentRun:
        """Mark the item reviewed and commit."""
        async with self._uow as repos:
            run = await owned_run(repos, command.run_id, self.scope(actor))
            run.dismiss(command.item_id)
            await repos.runs.save(run)
            await self._uow.commit()
        return run


@dataclass(frozen=True, kw_only=True)
class RunUndone:
    """What undoing a run took back: links removed, and items put back."""

    removed: int
    restored: int = 0


class UndoEnrichmentRun(
    CommandHandler[EnrichmentUnitOfWork, EnrichmentRunCommand, RunUndone]
):
    """Take back what a finished run did.

    The links it made are removed, bar one no longer as the run made it: pointed at
    another record, or filled from since. What an enrich run wrote into items is put
    back from the items' history, bar values changed since.
    """

    access: ClassVar[Access] = _WRITE

    def __init__(
        self, uow: EnrichmentUnitOfWork, guard: AccessGuard, writes: RunWrites
    ) -> None:
        super().__init__(uow, guard)
        self._writes = writes

    async def _handle(self, command: EnrichmentRunCommand, actor: Actor) -> RunUndone:
        """Put back what it wrote, then mark it undone, remove its links and commit."""
        scope = self.scope(actor)
        restored = 0
        async with self._uow as repos:
            run = await owned_run(repos, command.run_id, scope)
            # Checked before anything is put back, so a run not over is left alone.
            run.mark_undone(datetime.now(UTC))
        if run.kind is RunKind.ENRICH:
            restored = await self._writes.put_back(command.run_id, actor)
        removed = 0
        async with self._uow as repos:
            run = await owned_run(repos, command.run_id, scope)
            run.mark_undone(datetime.now(UTC))
            for result in run.results:
                for made in result.linked:
                    link = await repos.links.get_for_item(
                        result.item_id, made.provider, scope=scope
                    )
                    if (
                        link is not None
                        and link.id == made.link_id
                        and link.external_id == made.external_id
                        and not link.fields
                    ):
                        await repos.links.remove(link)
                        await record_link(
                            repos,
                            actor,
                            link_history.removed(
                                link, Origin(cause="undo", run_id=command.run_id)
                            ),
                        )
                        removed += 1
            await repos.runs.save(run)
            await self._uow.commit()
        return RunUndone(removed=removed, restored=restored)
