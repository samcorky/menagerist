"""The enrichment queue's job, as the worker runs it."""

from unittest.mock import AsyncMock, patch

import pytest

from app.entrypoints.api.shared import enrichment_jobs
from app.entrypoints.api.shared.job_catalogue import get_job_catalogue
from app.modules.enrichment.application.enrichment_runs import ENRICHMENT_QUEUE_JOB
from app.modules.enrichment.application.run_enrichment_queue import RunEnrichmentQueue
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.jobs import Lane, Overlap


def test_the_job_is_in_the_catalogue_and_coalesces() -> None:
    """It can be asked for on demand, on the heavy lane."""
    definition = get_job_catalogue().registry.get(ENRICHMENT_QUEUE_JOB)

    assert (definition.lane, definition.overlap) == (Lane.HEAVY, Overlap.COALESCE)
    schedules = enrichment_jobs.enrichment_job_contribution().schedules()
    assert schedules == {definition.schedule_key: "*/15 * * * *"}


@pytest.mark.integration
async def test_the_job_works_an_empty_queue(db_session: object) -> None:
    """Everything it composes can be built over the database."""
    with patch.object(
        RunEnrichmentQueue, "handle", new=AsyncMock(return_value=0)
    ) as handle:
        await enrichment_jobs.work_enrichment_queue(SYSTEM_ACTOR)

    handle.assert_awaited_once()
