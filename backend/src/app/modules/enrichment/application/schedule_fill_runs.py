"""Queue a fill run for each person whose linked items are due a check."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, ClassVar, Final

from app.modules.enrichment.application.enrichment_runs import ENRICHMENT_QUEUE_JOB
from app.modules.enrichment.application.setting_keys import SCHEDULED_CHECK
from app.modules.enrichment.domain.enrichment_run import (
    MAX_RUN_ITEMS,
    EnrichmentRun,
    RunKind,
)
from app.modules.enrichment.ports.unit_of_work import (
    EnrichmentRepos,
    EnrichmentUnitOfWork,
)
from app.shared_kernel.access import Access, System
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    import uuid

    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.job_queue import JobQueue
    from app.shared_kernel.settings import SettingsReader

# An item a fill run covered within this long is left for a later pass, so a schedule
# that runs more often than this does not check the same items again. A day under a
# week, so a weekly schedule that is a little late one time still finds them due.
CHECKED_WITHIN: Final = timedelta(days=6)


@dataclass(kw_only=True)
class ScheduleFillRunsCommand:
    """Request to queue the fill runs that are due."""


class ScheduleFillRuns(
    CommandHandler[EnrichmentUnitOfWork, ScheduleFillRunsCommand, int]
):
    """Queue one fill run per person over their linked items not checked lately.

    A scheduled run is the same fill run a person starts: it reads what the sources
    would put in each item and lists it for them, and writes nothing. Each person gets
    at most `MAX_RUN_ITEMS` items a pass, the oldest first; the rest wait for the next.
    A person who has turned the check off in their preferences is left out. Returns
    how many runs were queued.
    """

    access: ClassVar[Access] = System()

    def __init__(
        self,
        uow: EnrichmentUnitOfWork,
        guard: AccessGuard,
        jobs: JobQueue,
        settings: SettingsReader,
    ) -> None:
        super().__init__(uow, guard)
        self._jobs = jobs
        self._settings = settings

    async def _handle(self, command: ScheduleFillRunsCommand, actor: Actor) -> int:
        """Store a run for each person with items due, then ask for the queue's job."""
        async with self._uow as repos:
            due = await self._due(repos)
            for owner_id, items in due.items():
                run = EnrichmentRun.create(
                    owner_id, RunKind.FILL, items[:MAX_RUN_ITEMS], grants=None
                )
                await repos.runs.add(run)
            await self._uow.commit()
        if due:
            # After the commit, so the job finds them.
            await self._jobs.request(ENRICHMENT_QUEUE_JOB, requested_by=actor.id)
        return len(due)

    async def _due(self, repos: EnrichmentRepos) -> dict[uuid.UUID, list[uuid.UUID]]:
        """Each person's linked items to check, leaving out people who opted out."""
        everyone = ContentFilter.everyone()
        since = datetime.now(UTC) - CHECKED_WITHIN
        checked: dict[uuid.UUID, set[uuid.UUID]] = {}
        for run in await repos.runs.list_for_owner(scope=everyone):
            if run.kind is RunKind.FILL and run.owner_id and run.created_at >= since:
                checked.setdefault(run.owner_id, set()).update(run.item_ids)
        due: dict[uuid.UUID, list[uuid.UUID]] = {}
        linked = await repos.links.list_linked_items(scope=everyone)
        for owner_id, item_id in linked:
            if item_id not in checked.get(owner_id, ()):
                due.setdefault(owner_id, []).append(item_id)
        wanted = {
            owner_id
            for owner_id in due
            if await self._settings.get(SCHEDULED_CHECK, user_id=owner_id)
        }
        return {
            owner_id: items for owner_id, items in due.items() if owner_id in wanted
        }
