"""Writing what a fill run found, a batch of items at a time."""

import uuid
from typing import TYPE_CHECKING

import pytest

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
from app.modules.enrichment.application.apply_run_fills import (
    ApplyRunFills,
    ApplyRunFillsCommand,
    ApplyRunFillsResult,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.domain.enrichment_run import (
    EnrichmentRun,
    FillField,
    ItemResult,
    RunKind,
)
from app.modules.enrichment.domain.errors import RunNotFoundError
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import StaleVersionError, ValidationError

if TYPE_CHECKING:
    from tests.modules.enrichment.conftest import RowFactory, StubApply, StubReview

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
ONE, TWO, THREE = (uuid.uuid4() for _ in range(3))


class _World:
    def __init__(self, review: StubReview, apply: StubApply) -> None:
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
        )
        self.review = review
        self.apply = apply

    async def run(
        self, *results: ItemResult, kind: RunKind = RunKind.FILL
    ) -> EnrichmentRun:
        """A finished run holding `results`, one item each."""
        run = EnrichmentRun.create(
            ALICE.id, kind, [r.item_id for r in results], grants=None
        )
        run.start(run.created_at)
        for result in results:
            run.record(result)
        run.finish(run.created_at)
        await self.repos.runs.add(run)
        return run

    async def fill(
        self,
        run: EnrichmentRun,
        *items: uuid.UUID,
        actor: Actor = ALICE,
    ) -> ApplyRunFillsResult:
        return await ApplyRunFills(
            create_in_memory_enrichment_uow(self.repos),
            InMemoryAccessGuard(),
            self.review.as_use_case(),
            self.apply.as_use_case(),
        ).handle(ApplyRunFillsCommand(run_id=run.id, item_ids=items or None), actor)

    async def read(self, run: EnrichmentRun) -> EnrichmentRun:
        found = await self.repos.runs.get(run.id, scope=ContentFilter.everyone())
        assert found is not None
        return found


@pytest.fixture
def world(review_stub: StubReview, apply_stub: StubApply) -> _World:
    """A world over the scripted review and apply."""
    return _World(review_stub, apply_stub)


def _found(item: uuid.UUID, *fields: str) -> ItemResult:
    return ItemResult(
        item_id=item,
        fill=tuple(FillField(key=k, title=k.title(), value=None) for k in fields),
    )


def test_applying_a_fill_writes_content() -> None:
    """It changes items."""
    assert ApplyRunFills.access == Content(EnrichmentPermission.SOURCE_WRITE)


async def test_each_waiting_item_gets_its_reviews_default_choices(
    world: _World, fill_row: RowFactory
) -> None:
    """The ticked rows, from the review's own default source, and no others."""
    world.review.rows[ONE] = [fill_row("year"), fill_row("length", ticked=False)]
    world.review.rows[TWO] = [fill_row("tags", source="wiki")]
    run = await world.run(_found(ONE, "year"), _found(TWO, "tags"))

    result = await world.fill(run)

    assert result.filled == 2
    assert result.failed == []
    assert [
        (c.item_id, [(f.target, f.provider) for f in c.fields])
        for c in world.apply.commands
    ] == [(ONE, [("year", "films")]), (TWO, [("tags", "wiki")])]
    done = await world.read(run)
    assert [r.written for r in done.results] == [("year",), ("tags",)]
    assert (done.to_fill, done.filled, done.to_review) == (0, 2, 0)


async def test_each_write_carries_the_runs_id(
    world: _World, fill_row: RowFactory
) -> None:
    """The item's history can then undo the run together."""
    world.review.rows[ONE] = [fill_row("year")]
    run = await world.run(_found(ONE, "year"))

    await world.fill(run)

    assert [c.run_id for c in world.apply.commands] == [run.id]


async def test_only_the_items_asked_for_are_written(
    world: _World, fill_row: RowFactory
) -> None:
    """The rest stay waiting."""
    world.review.rows[ONE] = [fill_row("year")]
    world.review.rows[TWO] = [fill_row("year")]
    run = await world.run(_found(ONE, "year"), _found(TWO, "year"))

    result = await world.fill(run, TWO)

    assert result.filled == 1
    assert [c.item_id for c in world.apply.commands] == [TWO]
    assert (await world.read(run)).to_fill == 1


async def test_an_item_that_cannot_be_written_is_reported_and_stays_waiting(
    world: _World, fill_row: RowFactory
) -> None:
    """The others are still written."""
    world.review.rows[ONE] = [fill_row("year")]
    world.review.rows[TWO] = [fill_row("year")]
    world.apply.errors[ONE] = StaleVersionError(
        "This item has changed since you read it."
    )
    run = await world.run(_found(ONE, "year"), _found(TWO, "year"))

    result = await world.fill(run)

    assert result.filled == 1
    assert [(i, why) for i, why in result.failed] == [
        (ONE, "This item has changed since you read it.")
    ]
    done = await world.read(run)
    assert [tuple(f.key for f in r.fill) for r in done.results] == [("year",), ()]
    assert done.to_fill == 1


async def test_an_item_whose_review_fails_is_reported(world: _World) -> None:
    """Reading it failed, so nothing was written."""
    world.review.errors[ONE] = ValidationError("Not that.")
    run = await world.run(_found(ONE, "year"))

    result = await world.fill(run)

    assert (result.filled, [i for i, _ in result.failed]) == (0, [ONE])
    assert world.apply.commands == []


async def test_nothing_ticked_any_more_leaves_the_item_done_with_nothing_written(
    world: _World, fill_row: RowFactory
) -> None:
    """The sources moved on since the run: no write, and it leaves the list."""
    world.review.rows[ONE] = [fill_row("year", ticked=False)]
    run = await world.run(_found(ONE, "year"))

    result = await world.fill(run)

    assert result.filled == 0
    assert world.apply.commands == []
    (kept,) = (await world.read(run)).results
    assert (kept.written, kept.fill) == ((), ())


async def test_items_already_written_or_with_nothing_found_are_left_alone(
    world: _World,
) -> None:
    """Only waiting items are reviewed."""
    run = await world.run(
        ItemResult(item_id=ONE, written=("year",)),
        ItemResult(item_id=TWO),
    )

    result = await world.fill(run)

    assert (result.filled, world.review.asked) == (0, [])


async def test_only_a_fill_run_has_fields_to_write(world: _World) -> None:
    """A link run has none."""
    run = await world.run(ItemResult(item_id=ONE), kind=RunKind.LINK)

    with pytest.raises(ValidationError):
        await world.fill(run)


async def test_someone_elses_run_is_not_found(world: _World) -> None:
    """Runs belong to their owner."""
    run = await world.run(_found(ONE, "year"))

    with pytest.raises(RunNotFoundError):
        await world.fill(run, actor=BOB)
