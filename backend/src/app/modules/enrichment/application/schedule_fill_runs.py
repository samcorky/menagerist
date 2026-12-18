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
    """Queue one fill run per person over their items not checked lately.

    A scheduled run is the same fill run a person starts. Each item is first linked
    wherever a shared id leaves no doubt, so an item not yet linked is linked when an
    id in its fields proves the record; then the run reads what the sources would put
    in it and lists that for them. Linking is all it writes: the fields stay as they
    are until the person ticks them. Linked items come first, then items of types that
    have sources but no link yet. Each person gets at most `MAX_RUN_ITEMS` items a
    pass, the rest waiting for the next. A person who has turned the check off in
    their preferences is left out. Returns how many runs were queued.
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
        """Each person's items to check, leaving out people who opted out."""
        everyone = ContentFilter.everyone()
        since = datetime.now(UTC) - CHECKED_WITHIN
        checked: dict[uuid.UUID, set[uuid.UUID]] = {}
        for run in await repos.runs.list_for_owner(scope=everyone):
            if run.kind is RunKind.FILL and run.owner_id and run.created_at >= since:
                checked.setdefault(run.owner_id, set()).update(run.item_ids)
        due: dict[uuid.UUID, list[uuid.UUID]] = {}
        linked = await repos.links.list_linked_items(scope=everyone)
        # The ones with a source to ask but no link yet, behind the linked ones.
        for owner_id, item_id in [*linked, *await self._unlinked(repos, linked)]:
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
