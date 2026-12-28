"""The routes over the enrichment queue, over in-memory adapters."""

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from app.entrypoints.api.application import create_app
from app.entrypoints.api.shared.bridges.enrichment_run_writes import get_run_writes
from app.entrypoints.api.shared.bridges.job_queue import get_job_queue
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.modules.enrichment.adapters.api.dependencies import (
    get_apply_run_fills_use_case,
    get_enrichment_repos,
    get_enrichment_uow,
)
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
from app.modules.enrichment.adapters.platform.in_memory_run_writes import (
    InMemoryRunWrites,
)
from app.modules.enrichment.application.apply_run_fills import ApplyRunFills
from app.modules.enrichment.application.enrichment_runs import ENRICHMENT_QUEUE_JOB
from app.modules.enrichment.domain.enrichment_run import (
    EnrichmentRun,
    FillField,
    ItemResult,
    MadeLink,
)
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import StaleVersionError
from app.shared_kernel.job_queue import InMemoryJobQueue

if TYPE_CHECKING:
    from tests.modules.enrichment.conftest import RowFactory, StubApply, StubReview

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
ONE, TWO = uuid.uuid4(), uuid.uuid4()
RUNS = "/api/v1/enrichment/runs"


class _App:
    def __init__(self, review: StubReview, apply: StubApply) -> None:
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
        )
        self.jobs = InMemoryJobQueue()
        self.review, self.apply = review, apply
        self.actor = ALICE
        app = create_app()
        app.dependency_overrides[get_current_actor] = lambda: self.actor
        app.dependency_overrides[get_enrichment_repos] = lambda: self.repos
        app.dependency_overrides[get_enrichment_uow] = lambda: (
            create_in_memory_enrichment_uow(self.repos)
        )
        app.dependency_overrides[get_apply_run_fills_use_case] = lambda: ApplyRunFills(
            create_in_memory_enrichment_uow(self.repos),
            InMemoryAccessGuard(),
            self.review.as_use_case(),
            self.apply.as_use_case(),
        )
        app.dependency_overrides[get_job_queue] = lambda: self.jobs
        app.dependency_overrides[get_run_writes] = InMemoryRunWrites
        self.client = TestClient(app)

    def start(self, *items: uuid.UUID, kind: str = "link") -> dict[str, object]:
        response = self.client.post(
            RUNS,
            json={"kind": kind, "item_ids": [str(i) for i in items or (ONE,)]},
        )
        assert response.status_code == 202, response.text
        body: dict[str, object] = response.json()
        return body

    async def worked(self, run_id: str) -> EnrichmentRun:
        """Have the worker's part done: a link made for the first item, then over."""
        found = await self.repos.runs.get(uuid.UUID(run_id), scope=_all())
        assert found is not None
        found.start(found.created_at)
        found.record(
            ItemResult(
                item_id=found.item_ids[0],
                linked=(
                    MadeLink(
                        link_id=uuid.uuid4(),
                        provider="wikidata",
                        external_id="Q1",
                        title="Dune",
                        made_at=datetime(2026, 12, 5, 12, 0, 3, tzinfo=UTC),
                    ),
                ),
                choose=("tmdb",),
                failed=(("open_library", "It could not be reached."),),
            )
        )
        found.cancel(found.created_at)
        await self.repos.runs.save(found)
        return found


def _all() -> ContentFilter:
    """The worker reads any run."""
    return ContentFilter.everyone()


def test_starting_a_run_answers_it_queued_and_asks_for_the_job(
    review_stub: StubReview, apply_stub: StubApply
) -> None:
    """Accepted, with nothing done yet."""
    app = _App(review_stub, apply_stub)

    body = app.start(ONE, TWO, ONE)

    assert (body["kind"], body["status"], body["total"], body["done"]) == (
        "link",
        "queued",
        2,
        0,
    )
    assert body["results"] == []
    assert app.jobs.requests == [(ENRICHMENT_QUEUE_JOB, ALICE.id)]


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "link", "item_ids": []},
        {"kind": "link", "item_ids": [str(uuid.uuid4()) for _ in range(1001)]},
        {"kind": "paint", "item_ids": [str(ONE)]},
    ],
)
def test_an_unusable_request_starts_nothing(
    payload: dict[str, object], review_stub: StubReview, apply_stub: StubApply
) -> None:
    """No items, too many, or an unknown kind."""
    app = _App(review_stub, apply_stub)

    assert app.client.post(RUNS, json=payload).status_code == 422
    assert app.jobs.requests == []


async def test_a_run_reads_back_with_what_became_of_each_item(
    review_stub: StubReview, apply_stub: StubApply
) -> None:
    """Links, picks and failures."""
    app = _App(review_stub, apply_stub)
    run_id = str(app.start(ONE, TWO)["id"])
    await app.worked(run_id)

    body = app.client.get(f"{RUNS}/{run_id}").json()

    assert (body["linked"], body["to_review"], body["found_nothing"]) == (1, 1, 0)
    assert body["failed"] == 1
    [result] = body["results"]
    assert result == {
        "item_id": str(ONE),
        "linked": [
            {
                "provider": "wikidata",
                "external_id": "Q1",
                "title": "Dune",
                "made_at": "2026-12-05T12:00:03Z",
                "because": "",
            }
        ],
        "choose": ["tmdb"],
        "failed": [{"provider": "open_library", "reason": "It could not be reached."}],
        "fill": [],
        "written": [],
        "found": 0,
        "differs": [],
        "unlinked": False,
        "needs_review": True,
    }


def test_runs_are_listed_newest_first_a_page_at_a_time(
    review_stub: StubReview, apply_stub: StubApply
) -> None:
    """Summaries only, with a link to the rest."""
    app = _App(review_stub, apply_stub)
    first, second = app.start()["id"], app.start()["id"]

    page = app.client.get(RUNS, params={"limit": 1})

    assert [run["id"] for run in page.json()] == [second]
    assert "results" not in page.json()[0]
    rest = app.client.get(page.links["next"]["url"]).json()
    assert [run["id"] for run in rest] == [first]


def test_a_run_is_paused_resumed_and_cancelled(
    review_stub: StubReview, apply_stub: StubApply
) -> None:
    """Each answers the run as it now stands; a step that makes no sense is 409."""
    app = _App(review_stub, apply_stub)
    address = f"{RUNS}/{app.start()['id']}"

    assert app.client.post(f"{address}/pause").json()["status"] == "paused"
    assert app.client.post(f"{address}/resume").json()["status"] == "queued"
    assert app.client.post(f"{address}/cancel").json()["status"] == "cancelled"
    assert app.client.post(f"{address}/pause").status_code == 409


async def test_a_run_is_undone_and_a_review_entry_dismissed(
    review_stub: StubReview, apply_stub: StubApply
) -> None:
    """Undo answers how many links went; dismissing clears the entry."""
    app = _App(review_stub, apply_stub)
    run_id = str(app.start()["id"])
    address = f"{RUNS}/{run_id}"
    await app.worked(run_id)

    dismissed = app.client.post(f"{address}/items/{ONE}/dismiss")
    undone = app.client.post(f"{address}/undo")

    assert dismissed.json()["to_review"] == 0
    assert undone.json() == {"removed": 0, "restored": 0}
    assert app.client.get(address).json()["undone_at"] is not None


def test_another_persons_run_is_not_found(
    review_stub: StubReview, apply_stub: StubApply
) -> None:
    """Not listed, read or steered."""
    app = _App(review_stub, apply_stub)
    address = f"{RUNS}/{app.start()['id']}"
    app.actor = BOB

    assert app.client.get(RUNS).json() == []
    assert app.client.get(address).status_code == 404
    assert app.client.post(f"{address}/cancel").status_code == 404


async def test_a_fill_run_is_applied_and_each_item_that_failed_is_named(
    review_stub: StubReview, apply_stub: StubApply, fill_row: RowFactory
) -> None:
    """The run answers with what it now holds; a refused item stays waiting."""
    app = _App(review_stub, apply_stub)
    run_id = str(app.start(ONE, TWO, kind="fill")["id"])
    found = await app.repos.runs.get(uuid.UUID(run_id), scope=_all())
    assert found is not None
    found.start(found.created_at)
    year = (FillField(key="year", title="Year", value="1999"),)
    found.record(ItemResult(item_id=ONE, fill=year))
    found.record(ItemResult(item_id=TWO, fill=year))
    found.cancel(found.created_at)
    await app.repos.runs.save(found)
    review_stub.rows[ONE] = [fill_row("year")]
    review_stub.rows[TWO] = [fill_row("year")]
    apply_stub.errors[TWO] = StaleVersionError("It changed since you read it.")

    response = app.client.post(f"{RUNS}/{run_id}/apply", json={})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["filled"] == 1
    assert body["failed"] == [
        {"item_id": str(TWO), "reason": "It changed since you read it."}
    ]
    assert (body["run"]["to_fill"], body["run"]["filled"]) == (1, 1)
    assert [r["written"] for r in body["run"]["results"]] == [["year"], []]
    # The refused one still says what it would write, by the field's title.
    assert [r["fill"] for r in body["run"]["results"]] == [
        [],
        [{"key": "year", "title": "Year", "value": "1999"}],
    ]


def test_a_link_run_has_no_fields_to_apply(
    review_stub: StubReview, apply_stub: StubApply
) -> None:
    """It is refused as a bad request, and nothing is read."""
    app = _App(review_stub, apply_stub)
    run_id = app.start()["id"]

    response = app.client.post(f"{RUNS}/{run_id}/apply", json={"item_ids": [str(ONE)]})

    assert response.status_code == 400
    assert review_stub.asked == []
