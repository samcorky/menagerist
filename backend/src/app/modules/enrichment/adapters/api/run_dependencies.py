"""Use cases over the enrichment queue, for requests.

Apart from `dependencies`: these ask for the queue's job, and the job itself is built
from `dependencies`, so one file for both would import itself.
"""

from typing import Annotated

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.enrichment_run_writes import (
    GraphRunWrites,
    get_run_writes,
)
from app.entrypoints.api.shared.bridges.job_queue import get_job_queue
from app.modules.enrichment.adapters.api.dependencies import (
    get_enrichment_repos,
    get_enrichment_uow,
)
from app.modules.enrichment.application.collection_findings import (
    DismissCollectionFinding,
    ListCollectionFindings,
    RestoreCollectionFinding,
    StartCollectionScan,
)
from app.modules.enrichment.application.enrichment_runs import (
    CancelEnrichmentRun,
    DismissRunItem,
    GetEnrichmentRun,
    ListEnrichmentRuns,
    PauseEnrichmentRun,
    ResumeEnrichmentRun,
    StartEnrichmentRun,
    UndoEnrichmentRun,
)

# Needed at runtime: FastAPI reads these annotations.
from app.modules.enrichment.ports.unit_of_work import (
    EnrichmentRepos,
    EnrichmentUnitOfWork,
)
from app.shared_kernel.access_guard import AccessGuard
from app.shared_kernel.job_queue import JobQueue

_Uow = Annotated[EnrichmentUnitOfWork, Depends(get_enrichment_uow)]
_Repos = Annotated[EnrichmentRepos, Depends(get_enrichment_repos)]
_Guard = Annotated[AccessGuard, Depends(get_access_guard)]
_Jobs = Annotated[JobQueue, Depends(get_job_queue)]


def get_start_run_use_case(uow: _Uow, guard: _Guard, jobs: _Jobs) -> StartEnrichmentRun:
    """Build the start run use case."""
    return StartEnrichmentRun(uow, guard, jobs)


def get_resume_run_use_case(
    uow: _Uow, guard: _Guard, jobs: _Jobs
) -> ResumeEnrichmentRun:
    """Build the resume run use case."""
    return ResumeEnrichmentRun(uow, guard, jobs)


def get_list_runs_use_case(repos: _Repos, guard: _Guard) -> ListEnrichmentRuns:
    """Build the list runs use case."""
    return ListEnrichmentRuns(repos, guard)


def get_get_run_use_case(repos: _Repos, guard: _Guard) -> GetEnrichmentRun:
    """Build the get run use case."""
    return GetEnrichmentRun(repos, guard)


def get_pause_run_use_case(uow: _Uow, guard: _Guard) -> PauseEnrichmentRun:
    """Build the pause run use case."""
    return PauseEnrichmentRun(uow, guard)


def get_cancel_run_use_case(uow: _Uow, guard: _Guard) -> CancelEnrichmentRun:
    """Build the cancel run use case."""
    return CancelEnrichmentRun(uow, guard)


def get_dismiss_run_item_use_case(uow: _Uow, guard: _Guard) -> DismissRunItem:
    """Build the dismiss run item use case."""
    return DismissRunItem(uow, guard)


def get_undo_run_use_case(
    uow: _Uow,
    guard: _Guard,
    writes: Annotated[GraphRunWrites, Depends(get_run_writes)],
) -> UndoEnrichmentRun:
    """Build the undo run use case."""
    return UndoEnrichmentRun(uow, guard, writes)


def get_start_scan_use_case(
    uow: _Uow, guard: _Guard, jobs: _Jobs
) -> StartCollectionScan:
    """Build the start scan use case."""
    return StartCollectionScan(uow, guard, jobs)


def get_list_findings_use_case(repos: _Repos, guard: _Guard) -> ListCollectionFindings:
    """Build the list findings use case."""
    return ListCollectionFindings(repos, guard)


def get_dismiss_finding_use_case(uow: _Uow, guard: _Guard) -> DismissCollectionFinding:
    """Build the dismiss finding use case."""
    return DismissCollectionFinding(uow, guard)


def get_restore_finding_use_case(uow: _Uow, guard: _Guard) -> RestoreCollectionFinding:
    """Build the restore finding use case."""
    return RestoreCollectionFinding(uow, guard)
