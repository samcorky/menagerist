"""The routes over what scans found, over in-memory adapters."""

import uuid

from fastapi.testclient import TestClient

from app.entrypoints.api.application import create_app
from app.entrypoints.api.shared.bridges.job_queue import get_job_queue
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.modules.enrichment.adapters.api.dependencies import (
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
from app.modules.enrichment.application.enrichment_runs import ENRICHMENT_QUEUE_JOB
from app.modules.enrichment.domain.collection_finding import (
    CollectionFinding,
    MissingRecord,
)
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.job_queue import InMemoryJobQueue

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
FINDINGS = "/api/v1/enrichment/findings"


class _App:
    def __init__(self) -> None:
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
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

    async def find(
        self, owner: Actor = ALICE, *, hub: str = "c1", missing: int = 2
    ) -> CollectionFinding:
        """Keep a gap found for the person."""
        finding = CollectionFinding.create(
            owner.id,
            provider="tmdb",
            hub_kind="collection",
            hub_id=hub,
            hub_title=f"Hub {hub}",
            group_label="Films",
            work_kind="movie",
            have=2,
            total=2 + missing,
            at_least=False,
            missing=tuple(
                MissingRecord(external_id=str(n), title=f"Film {n}")
                for n in range(missing)
            ),
            owned_item_ids=(uuid.uuid4(),),
        )
        await self.repos.findings.add(finding)
        return finding

    async def match(self, owner: Actor, item: uuid.UUID) -> None:
        await self.repos.links.add(
            EnrichmentLink.create(owner.id, item, "tmdb", "movie", "m1", {})
        )


async def test_the_findings_list_biggest_gap_first_and_hides_what_is_dismissed() -> (
    None
):
    """Only the person's own, those set aside apart."""
    app = _App()
    small = await app.find(hub="small", missing=1)
    big = await app.find(hub="big", missing=4)
    away = await app.find(hub="away", missing=3)
    away.dismiss(away.created_at)
    await app.repos.findings.save(away)
    await app.find(BOB, hub="bobs")

    listed = app.client.get(FINDINGS).json()
    set_aside = app.client.get(FINDINGS, params={"dismissed": True}).json()

    assert [f["id"] for f in listed] == [str(big.id), str(small.id)]
    assert [f["id"] for f in set_aside] == [str(away.id)]
    first = listed[0]
    assert (first["have"], first["total"], first["hub_title"]) == (2, 6, "Hub big")
    assert first["missing"][0]["title"] == "Film 0"
    assert set_aside[0]["dismissed_at"] is not None


async def test_a_finding_is_dismissed_and_restored() -> None:
    """Setting aside and bringing back are both visible in the lists."""
    app = _App()
    finding = await app.find()

    gone = app.client.post(f"{FINDINGS}/{finding.id}/dismiss")
    assert gone.status_code == 200
    assert gone.json()["dismissed_at"] is not None
    assert app.client.get(FINDINGS).json() == []

    back = app.client.post(f"{FINDINGS}/{finding.id}/restore")
    assert back.status_code == 200
    assert back.json()["dismissed_at"] is None
    assert len(app.client.get(FINDINGS).json()) == 1


async def test_another_persons_finding_is_not_found() -> None:
    """It looks the same as one that is not there, and is left alone."""
    app = _App()
    bobs = await app.find(BOB)

    for verb in ("dismiss", "restore"):
        response = app.client.post(f"{FINDINGS}/{bobs.id}/{verb}")
        assert response.status_code == 404
    stored = await app.repos.findings.get(bobs.id, scope=ContentFilter.of(BOB.id))
    assert stored is not None
    assert stored.is_dismissed is False


async def test_a_scan_covers_the_persons_matched_items_and_asks_for_the_job() -> None:
    """One item each, and only the person's own."""
    app = _App()
    mine, also_mine, bobs = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await app.match(ALICE, mine)
    await app.match(ALICE, also_mine)
    await app.match(BOB, bobs)

    response = app.client.post(f"{FINDINGS}/scan")

    assert response.status_code == 202
    body = response.json()
    assert (body["kind"], body["status"], body["total"]) == ("scan", "queued", 2)
    assert [job[0] for job in app.jobs.requests] == [ENRICHMENT_QUEUE_JOB]


async def test_a_scan_with_nothing_matched_says_to_match_something_first() -> None:
    """There is nothing to look at."""
    app = _App()

    response = app.client.post(f"{FINDINGS}/scan")

    assert response.status_code == 400
    assert "Match some items" in response.json()["detail"]
    assert app.jobs.requests == []
