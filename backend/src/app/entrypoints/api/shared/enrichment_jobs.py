"""The enrichment queue's job, composed across modules.

Each item is linked as the run's owner, over the same item types as a request of
theirs, so the job is composed here rather than in the enrichment module.
"""

import asyncio
from typing import TYPE_CHECKING, Any, Final

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.enrichment_item_fields import (
    SessionItemFields,
    SessionItemValues,
)
from app.entrypoints.api.shared.bridges.graph_item_connections import (
    SessionItemConnections,
)
from app.entrypoints.api.shared.bridges.graph_item_types import SessionItemTypes
from app.entrypoints.api.shared.bridges.import_actors import build_import_actors
from app.entrypoints.api.shared.bridges.link_history import build_link_history
from app.entrypoints.api.shared.bridges.scheduling_job_queue import SchedulingJobQueue
from app.entrypoints.api.shared.settings_reader import get_settings_reader
from app.modules.enrichment.adapters.api.dependencies import (
    get_provider_registry,
    get_provider_settings,
)
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    create_enrichment_uow,
)
from app.modules.enrichment.adapters.platform.in_memory_item_pictures import (
    InMemoryItemPictures,
)
from app.modules.enrichment.application.auto_link_item import (
    AutoLinkItem,
    AutoLinkItemCommand,
)
from app.modules.enrichment.application.enrich_now import (
    EnrichNow,
    EnrichNowCommand,
    EnrichNowResult,
)
from app.modules.enrichment.application.enrichment_runs import ENRICHMENT_QUEUE_JOB
from app.modules.enrichment.application.fill_plan import default_fill
from app.modules.enrichment.application.forget_expired_records import (
    ForgetExpiredRecords,
    ForgetExpiredRecordsCommand,
)
from app.modules.enrichment.application.review_all_sources import (
    ReviewAllSources,
    ReviewAllSourcesQuery,
)
from app.modules.enrichment.application.run_enrichment_queue import (
    RunEnrichmentQueue,
    RunEnrichmentQueueCommand,
)
from app.modules.enrichment.application.save_source_picture import SaveSourcePicture
from app.modules.enrichment.application.scan_item_for_gaps import (
    ItemScanOutcome,
    ScanItemForGaps,
    ScanItemForGapsCommand,
)
from app.modules.enrichment.application.schedule_fill_runs import (
    CHECKED_WITHIN,
    ScheduledCheck,
    ScheduleFillRuns,
    ScheduleFillRunsCommand,
)
from app.modules.scheduling.adapters.persistence.unit_of_work import (
    create_scheduling_uow,
)
from app.modules.scheduling.domain.registry import JobRegistry
from app.platform.config import get_enrichment_schedule_settings
from app.platform.database import get_session_factory
from app.shared_kernel.jobs import JobContribution, JobDefinition, JobResult, Lane, job
from app.shared_kernel.progress import NULL_PROGRESS

if TYPE_CHECKING:
    import uuid
    from collections.abc import Awaitable, Callable

    from app.modules.enrichment.application.auto_link_item import ItemLinkOutcome
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.enrichment_run import FillField
    from app.modules.enrichment.ports.item_fields import ItemFields
    from app.modules.enrichment.ports.item_pictures import ItemPictures
    from app.modules.enrichment.ports.item_types import ItemTypes
    from app.modules.enrichment.ports.provider_settings import ProviderSettings
    from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.progress import ProgressReporter


_SCHEDULE_KEY: Final = "enrichment.queue_schedule"
# A run asks for the job when it is queued; this catches one whose request was lost.
_SCHEDULE: Final = "*/15 * * * *"
_DEFINITION = JobDefinition(
    job_key=ENRICHMENT_QUEUE_JOB,
    lane=Lane.HEAVY,
    schedule_key=_SCHEDULE_KEY,
    title="Work the enrichment queue",
    description=(
        "Links items to their sources, and finds what they would fill in, for runs "
        + "people have started, a minute at a time and in turns. It starts by "
        + "itself when a run is queued."
    ),
)
_CHECK_KEY: Final = "enrichment.schedule"
_CHECK_DEFINITION = JobDefinition(
    job_key="enrichment.check_linked",
    schedule_key=_CHECK_KEY,
    title="Check linked items against their sources",
    description=(
        "Queues a run for each person over their items that have sources: it links "
        + "an item wherever a shared id leaves no doubt, then reads what the sources "
        + "would put in it and lists that on the Sources page. It fills in nothing. "
        + "On a schedule it leaves items checked in the last 6 days; run by hand it "
        + "checks every item. Off until a schedule is set."
    ),
    # By hand an administrator wants every item read now, not only the ones the
    # schedule's window has let through.
    run_now_requires={"every_item": True},
    inputs={
        "type": "object",
        "properties": {
            "every_item": {
                "type": "boolean",
                "title": "Every item",
                "description": "Check items checked in the last 6 days too.",
                "default": False,
            },
        },
    },
)


def fill_planner(
    uow: Callable[[], EnrichmentUnitOfWork],
    guard: AccessGuard,
    registry: ProviderRegistry,
    settings: ProviderSettings,
    item_types: ItemTypes,
    item_fields: ItemFields,
    pictures: ItemPictures,
) -> Callable[[uuid.UUID, Actor], Awaitable[tuple[FillField, ...]]]:
    """Return how a fill run reads what an item's sources would put in it.

    It asks the review a person would open and keeps the fields that review ticks by
    default, with their titles and values, so the run and the review cannot
    disagree. Nothing is written.
    """

    async def plan_fill(item_id: uuid.UUID, owner: Actor) -> tuple[FillField, ...]:
        async with uow() as repos:
            review = await ReviewAllSources(
                repos, guard, registry, settings, item_types, item_fields, pictures
            ).handle(ReviewAllSourcesQuery(item_id=item_id), owner)
        return default_fill(review.rows, review.fields)

    return plan_fill


@job(_DEFINITION)
async def work_enrichment_queue(
    actor: Actor, progress: ProgressReporter = NULL_PROGRESS
) -> None:
    """Work the queue for one slice."""
    factory = get_session_factory()
    guard = get_access_guard()
    item_types = SessionItemTypes(factory)
    item_values = SessionItemValues(factory)

    async def link(item_id: uuid.UUID, owner: Actor) -> ItemLinkOutcome:
        return await AutoLinkItem(
            create_enrichment_uow(factory, build_link_history),
            guard,
            get_provider_registry(),
            get_provider_settings(),
            item_types,
            item_values,
        ).handle(AutoLinkItemCommand(item_id=item_id), owner)

    async def scan(item_id: uuid.UUID, owner: Actor) -> ItemScanOutcome:
        return await ScanItemForGaps(
            create_enrichment_uow(factory),
            guard,
            get_provider_registry(),
            get_provider_settings(),
            item_types,
            SessionItemConnections(factory),
        ).handle(ScanItemForGapsCommand(item_id=item_id), owner)

    async def enrich(command: EnrichNowCommand, owner: Actor) -> EnrichNowResult:
        # Keeps no pictures (`cover` is off), so none is ever held or saved here.
        pictures = InMemoryItemPictures()
        registry = get_provider_registry()
        settings = get_provider_settings()
        return await EnrichNow(
            create_enrichment_uow(factory, build_link_history),
            guard,
            registry,
            settings,
            item_types,
            SessionItemFields(factory),
            pictures,
            SaveSourcePicture(guard, registry, settings, pictures, item_types),
        ).handle(command, owner)

    await RunEnrichmentQueue(
        lambda: create_enrichment_uow(factory, build_link_history),
        guard,
        build_import_actors(factory),
        link,
        fill_planner(
            lambda: create_enrichment_uow(factory, build_link_history),
            guard,
            get_provider_registry(),
            get_provider_settings(),
            item_types,
            SessionItemFields(factory),
            # A fill run keeps no pictures, so nothing is ever held or saved here.
            InMemoryItemPictures(),
        ),
        scan,
        enrich,
        # It only ever asks for itself again.
        SchedulingJobQueue(
            lambda: create_scheduling_uow(factory), JobRegistry([_DEFINITION])
        ),
        pause=asyncio.sleep,
    ).handle(RunEnrichmentQueueCommand(), actor)


@job(_CHECK_DEFINITION)
async def check_linked_items(
    actor: Actor,
    progress: ProgressReporter = NULL_PROGRESS,
    arguments: dict[str, Any] | None = None,
) -> JobResult:
    """Queue a fill run and a scan for each person with items due a check."""
    every_item = bool((arguments or {}).get("every_item", False))
    factory = get_session_factory()
    check = await ScheduleFillRuns(
        create_enrichment_uow(factory),
        get_access_guard(),
        SchedulingJobQueue(
            lambda: create_scheduling_uow(factory), JobRegistry([_DEFINITION])
        ),
        get_settings_reader(),
        SessionItemTypes(factory),
    ).handle(ScheduleFillRunsCommand(every_item=every_item), actor)
    return check_summary(check)


_FORGET_KEY: Final = "enrichment.forget_schedule"
# Once a day is enough: a source's limit is months, not hours.
_FORGET_SCHEDULE: Final = "17 3 * * *"
_FORGET_DEFINITION = JobDefinition(
    job_key="enrichment.forget_expired",
    schedule_key=_FORGET_KEY,
    title="Forget source data past its time",
    description=(
        "Forgets what a source gave about an item once that source's terms no "
        + "longer let it be kept, such as TMDB's six months. The next read of the "
        + "item's sources fills it in again. Items' own fields are not touched."
    ),
)


@job(_FORGET_DEFINITION)
async def forget_expired_records(
    actor: Actor,
    progress: ProgressReporter = NULL_PROGRESS,
    arguments: dict[str, Any] | None = None,
) -> JobResult:
    """Forget kept records past their sources' limits."""
    gone = await ForgetExpiredRecords(
        create_enrichment_uow(get_session_factory()),
        get_access_guard(),
        get_provider_registry(),
    ).handle(ForgetExpiredRecordsCommand(), actor)
    return JobResult(
        message=f"Forgot what sources gave on {_count(gone, 'link', 'links')}.",
        counts={"links": gone},
    )


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def check_summary(check: ScheduledCheck) -> JobResult:
    """Word what a source check queued, and what it left and why."""
    queued = [
        f"{what} for {_count(runs.people, 'person', 'people')} "
        + f"({_count(runs.items, 'item', 'items')})"
        for what, runs in (
            ("fill runs", check.fills),
            ("enrich runs", check.enriches),
            ("scans", check.scans),
        )
        if runs.people
    ]
    parts = [f"Queued {' and '.join(queued)}" if queued else "Queued no runs"]
    if check.checked_lately:
        days = CHECKED_WITHIN.days
        lately = _count(check.checked_lately, "item was", "items were")
        due = f", next due on {check.next_due:%Y-%m-%d}" if check.next_due else ""
        parts.append(f"{lately} checked within {days} days{due}")
    if check.in_a_run:
        held = _count(check.in_a_run, "item is", "items are")
        parts.append(f"{held} already in a run not yet worked")
    if check.held_over:
        waiting = _count(check.held_over, "item waits", "items wait")
        parts.append(f"{waiting} for the next pass")
    if check.turned_off:
        people = _count(check.turned_off, "person has", "people have")
        parts.append(f"{people} the check turned off")
    return JobResult(
        message="; ".join(parts) + ".",
        counts={
            "fill_people": check.fills.people,
            "fill_items": check.fills.items,
            "enrich_people": check.enriches.people,
            "enrich_items": check.enriches.items,
            "scan_people": check.scans.people,
            "scan_items": check.scans.items,
            "checked_lately": check.checked_lately,
            "in_a_run": check.in_a_run,
            "held_over": check.held_over,
            "turned_off": check.turned_off,
        },
    )


def _schedules() -> dict[str, str]:
    return {
        _SCHEDULE_KEY: _SCHEDULE,
        _CHECK_KEY: get_enrichment_schedule_settings().schedule,
        _FORGET_KEY: _FORGET_SCHEDULE,
    }


def enrichment_job_contribution() -> JobContribution:
    """The jobs that work the enrichment queue and fill it on a schedule."""
    return JobContribution.from_handlers(
        work_enrichment_queue,
        check_linked_items,
        forget_expired_records,
        schedules=_schedules,
    )
