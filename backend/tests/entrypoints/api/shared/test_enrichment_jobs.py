"""The enrichment queue's job, as the worker runs it."""

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, patch

import pytest

from app.entrypoints.api.shared import enrichment_jobs
from app.entrypoints.api.shared.job_catalogue import get_job_catalogue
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
from app.modules.enrichment.adapters.platform.in_memory_item_fields import (
    InMemoryItemFields,
)
from app.modules.enrichment.adapters.platform.in_memory_item_pictures import (
    InMemoryItemPictures,
)
from app.modules.enrichment.adapters.platform.in_memory_item_types import (
    InMemoryItemTypes,
)
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.enrichment_runs import ENRICHMENT_QUEUE_JOB
from app.modules.enrichment.application.forget_expired_records import (
    ForgetExpiredRecords,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.application.run_enrichment_queue import RunEnrichmentQueue
from app.modules.enrichment.application.schedule_fill_runs import (
    QueuedRuns,
    ScheduledCheck,
    ScheduleFillRuns,
)
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.enrichment_run import FillField
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR, Actor
from app.shared_kernel.jobs import Lane, Overlap

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable


def test_the_job_is_in_the_catalogue_and_coalesces() -> None:
    """It can be asked for on demand, on the heavy lane."""
    definition = get_job_catalogue().registry.get(ENRICHMENT_QUEUE_JOB)

    assert (definition.lane, definition.overlap) == (Lane.HEAVY, Overlap.COALESCE)
    schedules = enrichment_jobs.enrichment_job_contribution().schedules()
    assert schedules.get(definition.schedule_key or "") == "*/15 * * * *"


def test_forgetting_expired_source_data_runs_every_night() -> None:
    """It needs no schedule set: a source's terms hold whether or not checks run."""
    definition = get_job_catalogue().registry.get("enrichment.forget_expired")
    schedules = enrichment_jobs.enrichment_job_contribution().schedules()

    assert schedules.get(definition.schedule_key or "") == "17 3 * * *"


@pytest.mark.integration
async def test_forgetting_expired_source_data_runs_over_the_database(
    db_session: object,
) -> None:
    """Everything it composes can be built over the database, and it says how many."""
    with patch.object(
        ForgetExpiredRecords, "handle", new=AsyncMock(return_value=3)
    ) as handle:
        result = await enrichment_jobs.forget_expired_records(SYSTEM_ACTOR)

    assert result.message == "Forgot what sources gave on 3 links."
    assert result.counts == {"links": 3}
    assert handle.await_count == 1


def test_the_check_of_linked_items_is_off_until_a_schedule_is_set() -> None:
    """It is a job of its own, with the administrator's schedule and none by default."""
    definition = get_job_catalogue().registry.get("enrichment.check_linked")
    schedules = enrichment_jobs.enrichment_job_contribution().schedules()

    assert definition.schedule_key == "enrichment.schedule"
    assert schedules == {**schedules, "enrichment.schedule": ""}


@pytest.mark.integration
async def test_the_check_of_linked_items_runs_over_the_database(
    db_session: object,
) -> None:
    """Everything it composes can be built over the database."""
    with patch.object(
        ScheduleFillRuns, "handle", new=AsyncMock(return_value=ScheduledCheck())
    ) as handle:
        scheduled = await enrichment_jobs.check_linked_items(SYSTEM_ACTOR)
        by_hand = await enrichment_jobs.check_linked_items(
            SYSTEM_ACTOR, arguments={"every_item": True}
        )

    assert scheduled.message == "Queued no runs."
    assert by_hand.message == "Queued no runs."
    commands = [call.args[0] for call in handle.await_args_list]
    assert [c.every_item for c in commands] == [False, True]


def test_the_check_of_linked_items_checks_every_item_when_run_by_hand() -> None:
    """The schedule keeps its window; Run now always sets `every_item`."""
    definition = get_job_catalogue().registry.get("enrichment.check_linked")

    assert definition.run_now_requires == {"every_item": True}
    assert definition.arguments_with_defaults({}) == {"every_item": False}


def test_a_check_says_what_it_queued_and_what_it_left() -> None:
    """Runs per kind, then each reason items were left, with the counts behind it."""
    check = ScheduledCheck(
        fills=QueuedRuns(people=2, items=40),
        scans=QueuedRuns(people=1, items=1),
        checked_lately=25,
        next_due=datetime(2027, 1, 2, 3, 0, tzinfo=UTC),
        held_over=1,
        turned_off=1,
    )

    result = enrichment_jobs.check_summary(check)

    assert result.message == (
        "Queued fill runs for 2 people (40 items) and scans for 1 person (1 item); "
        + "25 items were checked within 6 days, next due on 2027-01-02; "
        + "1 item waits for the next pass; 1 person has the check turned off."
    )
    assert result.counts["fill_items"] == 40
    assert result.counts["checked_lately"] == 25


def test_a_check_that_queued_nothing_says_why() -> None:
    """Plural wording, and no date when nothing is waiting on the window."""
    check = ScheduledCheck(checked_lately=1, in_a_run=3, held_over=2, turned_off=2)

    assert enrichment_jobs.check_summary(check).message == (
        "Queued no runs; 1 item was checked within 6 days; "
        + "3 items are already in a run not yet worked; "
        + "2 items wait for the next pass; 2 people have the check turned off."
    )


@pytest.mark.integration
async def test_the_job_works_an_empty_queue(db_session: object) -> None:
    """Everything it composes can be built over the database."""
    with patch.object(
        RunEnrichmentQueue, "handle", new=AsyncMock(return_value=0)
    ) as handle:
        await enrichment_jobs.work_enrichment_queue(SYSTEM_ACTOR)

    handle.assert_awaited_once()


ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
FILM = TypeRef(id=uuid.uuid4(), slug="film", parent_id=None, field_keys=frozenset())
ITEM = uuid.uuid4()


async def _planner(
    *, linked: bool, year: object | None = None
) -> Callable[[uuid.UUID, Actor], Awaitable[tuple[FillField, ...]]]:
    """A fill planner over one film item, with `films` as its type's source."""
    repos = EnrichmentRepos(
        links=InMemoryEnrichmentLinkRepository(),
        type_sources=InMemoryTypeSourceRepository(),
        runs=InMemoryEnrichmentRunRepository(),
        rejections=InMemoryRejectedMatchRepository(),
        findings=InMemoryCollectionFindingRepository(),
    )
    uow = create_in_memory_enrichment_uow(repos)
    item_types = InMemoryItemTypes()
    item_types.add_type(ALICE.id, FILM)
    item_types.add_item(ALICE.id, ITEM, ItemType(type=FILM))
    items = InMemoryItemFields()
    items.add(
        ALICE.id,
        ITEM,
        ItemSnapshot(
            name="The Matrix",
            description=None,
            tags=[],
            attributes={} if year is None else {"year": year},
            version=datetime(2026, 12, 5, 12, tzinfo=UTC),
            fields={
                "name": FieldInfo(kind=TargetKind.TEXT, label="Name"),
                "year": FieldInfo(kind=TargetKind.PARTIAL_DATE, label="Year"),
            },
        ),
    )
    info = ProviderInfo(
        key="films", label="Films", kinds=(RecordKind(key="movie", label="Movies"),)
    )
    registry = ProviderRegistry(
        [
            InMemoryEnrichmentProvider(
                info, {"movie": {"films-1": ("M", {"year": "1999-03-31"})}}
            )
        ]
    )
    async with uow as open_repos:
        await open_repos.type_sources.replace_for_type(
            FILM.id,
            [TypeSource.create(ALICE.id, FILM.id, "films", "movie", {}, 0)],
            owner_id=ALICE.id,
        )
        if linked:
            await open_repos.links.add(
                EnrichmentLink.create(ALICE.id, ITEM, "films", "movie", "films-1", {})
            )
        await uow.commit()
    return enrichment_jobs.fill_planner(
        lambda: create_in_memory_enrichment_uow(repos),
        InMemoryAccessGuard(),
        registry,
        InMemoryProviderSettings(["films"]),
        item_types,
        items,
        InMemoryItemPictures(),
    )


async def test_the_fill_planner_names_the_fields_the_review_ticks() -> None:
    """The run reads what a person's review would tick, and writes nothing."""
    plan = await _planner(linked=True)

    assert await plan(ITEM, ALICE) == (
        FillField(key="year", title="Year", value="1999-03-31"),
    )


async def test_the_fill_planner_leaves_out_what_the_review_does_not_tick() -> None:
    """A field the item already holds differently is the person's to decide."""
    plan = await _planner(linked=True, year="1998")

    assert await plan(ITEM, ALICE) == ()


async def test_the_fill_planner_has_nothing_for_an_item_that_is_not_matched() -> None:
    """With no match at any source there is nothing to fill from."""
    plan = await _planner(linked=False)

    assert await plan(ITEM, ALICE) == ()
