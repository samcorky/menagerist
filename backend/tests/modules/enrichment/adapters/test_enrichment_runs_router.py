"""The routes over the enrichment queue, over in-memory adapters."""

import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.entrypoints.api.application import create_app
from app.entrypoints.api.shared.bridges.job_queue import get_job_queue
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.modules.enrichment.adapters.api.dependencies import (
    get_enrichment_repos,
    get_enrichment_uow,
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
from app.modules.enrichment.application.enrichment_runs import ENRICHMENT_QUEUE_JOB
from app.modules.enrichment.domain.enrichment_run import (
    EnrichmentRun,
    ItemResult,
    MadeLink,
)
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.job_queue import InMemoryJobQueue

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
ONE, TWO = uuid.uuid4(), uuid.uuid4()
RUNS = "/api/v1/enrichment/runs"


class _App:
    def __init__(self) -> None:
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
        )
        self.jobs = InMemoryJobQueue()
        self.actor = ALICE
        app = create_app()
        app.dependency_overrides[get_current_actor] = lambda: self.actor
        app.dependency_overrides[get_enrichment_repos] = lambda: self.repos
        app.dependency_overrides[get_enrichment_uow] = lambda: (
            create_in_memory_enrichment_uow(self.repos)
        )
        app.dependency_overrides[get_job_queue] = lambda: self.jobs
        self.client = TestClient(app)

    def start(self, *items: uuid.UUID) -> dict[str, object]:
        response = self.client.post(
            RUNS, json={"kind": "link", "item_ids": [str(i) for i in items or (ONE,)]}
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


def test_starting_a_run_answers_it_queued_and_asks_for_the_job() -> None:
    """Accepted, with nothing done yet."""
    app = _App()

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
def test_an_unusable_request_starts_nothing(payload: dict[str, object]) -> None:
    """No items, too many, or an unknown kind."""
    app = _App()

    assert app.client.post(RUNS, json=payload).status_code == 422
    assert app.jobs.requests == []


async def test_a_run_reads_back_with_what_became_of_each_item() -> None:
    """Links, picks and failures."""
    app = _App()
    run_id = str(app.start(ONE, TWO)["id"])
    await app.worked(run_id)

    body = app.client.get(f"{RUNS}/{run_id}").json()

    assert (body["linked"], body["to_review"], body["found_nothing"]) == (1, 1, 0)
    [result] = body["results"]
    assert result == {
        "item_id": str(ONE),
        "linked": [
            {
                "provider": "wikidata",
                "external_id": "Q1",
                "title": "Dune",
                "made_at": "2026-12-05T12:00:03Z",
            }
        ],
        "choose": ["tmdb"],
        "failed": [{"provider": "open_library", "reason": "It could not be reached."}],
        "needs_review": True,
    }


def test_runs_are_listed_newest_first_a_page_at_a_time() -> None:
    """Summaries only, with a link to the rest."""
    app = _App()
    first, second = app.start()["id"], app.start()["id"]

    page = app.client.get(RUNS, params={"limit": 1})

    assert [run["id"] for run in page.json()] == [second]
    assert "results" not in page.json()[0]
    rest = app.client.get(page.links["next"]["url"]).json()
    assert [run["id"] for run in rest] == [first]


def test_a_run_is_paused_resumed_and_cancelled() -> None:
    """Each answers the run as it now stands; a step that makes no sense is 409."""
    app = _App()
    address = f"{RUNS}/{app.start()['id']}"

    assert app.client.post(f"{address}/pause").json()["status"] == "paused"
    assert app.client.post(f"{address}/resume").json()["status"] == "queued"
    assert app.client.post(f"{address}/cancel").json()["status"] == "cancelled"
    assert app.client.post(f"{address}/pause").status_code == 409


async def test_a_run_is_undone_and_a_review_entry_dismissed() -> None:
    """Undo answers how many links went; dismissing clears the entry."""
    app = _App()
    run_id = str(app.start()["id"])
    address = f"{RUNS}/{run_id}"
    await app.worked(run_id)

    dismissed = app.client.post(f"{address}/items/{ONE}/dismiss")
    undone = app.client.post(f"{address}/undo")

    assert dismissed.json()["to_review"] == 0
    assert undone.json() == {"removed": 0}
    assert app.client.get(address).json()["undone_at"] is not None


def test_another_persons_run_is_not_found() -> None:
    """Not listed, read or steered."""
    app = _App()
    address = f"{RUNS}/{app.start()['id']}"
    app.actor = BOB

    assert app.client.get(RUNS).json() == []
    assert app.client.get(address).status_code == 404
    assert app.client.post(f"{address}/cancel").status_code == 404
