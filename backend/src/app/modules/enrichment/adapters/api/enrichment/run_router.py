"""Routes over the enrichment queue."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.http.http_headers import (
    paging_responses,
    set_page_headers,
)
from app.entrypoints.api.shared.http.parameters import NewestFirstPageParams, NodeId
from app.entrypoints.api.shared.http.problem_response import error_response
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.enrichment.adapters.api.dependencies import (
    get_apply_run_fills_use_case,
)
from app.modules.enrichment.adapters.api.enrichment.run_schemas import (
    RUN_EXAMPLE,
    ApplyRunFillsRequest,
    ApplyRunFillsResponse,
    RunFillFailureResponse,
    RunResponse,
    RunSummaryResponse,
    StartRunRequest,
    UndoRunResponse,
)
from app.modules.enrichment.adapters.api.run_dependencies import (
    get_cancel_run_use_case,
    get_dismiss_run_item_use_case,
    get_get_run_use_case,
    get_list_runs_use_case,
    get_pause_run_use_case,
    get_resume_run_use_case,
    get_start_run_use_case,
    get_undo_run_use_case,
)
from app.modules.enrichment.application.apply_run_fills import (
    ApplyRunFills,
    ApplyRunFillsCommand,
)
from app.modules.enrichment.application.enrichment_runs import (
    CancelEnrichmentRun,
    DismissRunItem,
    DismissRunItemCommand,
    EnrichmentRunCommand,
    EnrichmentRunSort,
    GetEnrichmentRun,
    ListEnrichmentRuns,
    ListEnrichmentRunsQuery,
    PauseEnrichmentRun,
    ResumeEnrichmentRun,
    StartEnrichmentRun,
    StartEnrichmentRunCommand,
    UndoEnrichmentRun,
)
from app.modules.enrichment.domain.errors import InvalidRunStateError, RunNotFoundError
from app.shared_kernel.actor import Actor

router = APIRouter(
    prefix="/enrichment/runs", tags=["Enrichment"], route_class=PermissionAwareRoute
)

RunId = Annotated[uuid.UUID, Path(description="The run's id.")]
_ActorDep = Annotated[Actor, Depends(get_current_actor)]
_NOT_FOUND = error_response(RunNotFoundError, detail="Run not found.")
_CHANGE = {
    **_NOT_FOUND,
    **error_response(
        InvalidRunStateError, detail="Cannot pause a run that is cancelled."
    ),
}


@router.post(
    "",
    status_code=202,
    response_model=RunResponse,
    operation_id="start_enrichment_run",
    responses={202: {"content": {"application/json": {"example": RUN_EXAMPLE}}}},
)
async def start_enrichment_run(
    payload: StartRunRequest,
    use_case: Annotated[StartEnrichmentRun, Depends(get_start_run_use_case)],
    actor: _ActorDep,
) -> RunResponse:
    """Queue work over some items, done in the background.

    `link` links each item to its type's other sources wherever a shared id gives
    exactly one record; anything else is left for you to review. It changes no values.
    Items are checked as they are worked, so one you cannot see is reported there.
    """
    command = StartEnrichmentRunCommand(
        kind=payload.kind, item_ids=tuple(payload.item_ids)
    )
    return RunResponse.from_domain(await use_case.handle(command, actor))


@router.get(
    "",
    response_model=list[RunSummaryResponse],
    operation_id="list_enrichment_runs",
    responses=paging_responses("Runs"),
)
async def list_enrichment_runs(
    request: Request,
    response: Response,
    use_case: Annotated[ListEnrichmentRuns, Depends(get_list_runs_use_case)],
    actor: _ActorDep,
    page: Annotated[NewestFirstPageParams[EnrichmentRunSort], Query()],
) -> list[RunSummaryResponse]:
    """List your runs, newest first."""
    result = await use_case.handle(
        ListEnrichmentRunsQuery(
            after=page.cursor,
            limit=page.limit,
            sort=page.first_sort,
            order=page.first_order,
            then_by=page.then_by,
        ),
        actor,
    )
    set_page_headers(request, response, result)
    return [RunSummaryResponse.from_domain(run) for run in result.items]


@router.get(
    "/{run_id}",
    response_model=RunResponse,
    operation_id="get_enrichment_run",
    responses={**_NOT_FOUND},
)
async def get_enrichment_run(
    run_id: RunId,
    use_case: Annotated[GetEnrichmentRun, Depends(get_get_run_use_case)],
    actor: _ActorDep,
) -> RunResponse:
    """Read a run: how far it has got and what became of each item."""
    command = EnrichmentRunCommand(run_id=run_id)
    return RunResponse.from_domain(await use_case.handle(command, actor))


@router.post(
    "/{run_id}/pause",
    response_model=RunResponse,
    operation_id="pause_enrichment_run",
    responses={**_CHANGE},
)
async def pause_enrichment_run(
    run_id: RunId,
    use_case: Annotated[PauseEnrichmentRun, Depends(get_pause_run_use_case)],
    actor: _ActorDep,
) -> RunResponse:
    """Stop a run after the item in hand, until you resume it."""
    command = EnrichmentRunCommand(run_id=run_id)
    return RunResponse.from_domain(await use_case.handle(command, actor))


@router.post(
    "/{run_id}/resume",
    response_model=RunResponse,
    operation_id="resume_enrichment_run",
    responses={**_CHANGE},
)
async def resume_enrichment_run(
    run_id: RunId,
    use_case: Annotated[ResumeEnrichmentRun, Depends(get_resume_run_use_case)],
    actor: _ActorDep,
) -> RunResponse:
    """Queue a paused run again."""
    command = EnrichmentRunCommand(run_id=run_id)
    return RunResponse.from_domain(await use_case.handle(command, actor))


@router.post(
    "/{run_id}/cancel",
    response_model=RunResponse,
    operation_id="cancel_enrichment_run",
    responses={**_CHANGE},
)
async def cancel_enrichment_run(
    run_id: RunId,
    use_case: Annotated[CancelEnrichmentRun, Depends(get_cancel_run_use_case)],
    actor: _ActorDep,
) -> RunResponse:
    """End a run after the item in hand, keeping what it did."""
    command = EnrichmentRunCommand(run_id=run_id)
    return RunResponse.from_domain(await use_case.handle(command, actor))


@router.post(
    "/{run_id}/apply",
    response_model=ApplyRunFillsResponse,
    operation_id="apply_enrichment_run_fills",
    responses={**_CHANGE},
)
async def apply_enrichment_run_fills(
    run_id: RunId,
    body: ApplyRunFillsRequest,
    use_case: Annotated[ApplyRunFills, Depends(get_apply_run_fills_use_case)],
    actor: _ActorDep,
) -> ApplyRunFillsResponse:
    """Write what a fill run found into its items, as ticking every default would.

    Each item is read from its sources again and written as a review would, so what
    goes in is what they say now and an item you changed meanwhile is left alone and
    reported. Each write can be undone from the item.
    """
    result = await use_case.handle(
        ApplyRunFillsCommand(
            run_id=run_id,
            item_ids=None if body.item_ids is None else tuple(body.item_ids),
        ),
        actor,
    )
    return ApplyRunFillsResponse(
        run=RunResponse.from_domain(result.run),
        filled=result.filled,
        failed=[
            RunFillFailureResponse(item_id=item_id, reason=reason)
            for item_id, reason in result.failed
        ],
    )


@router.post(
    "/{run_id}/undo",
    response_model=UndoRunResponse,
    operation_id="undo_enrichment_run",
    responses={**_CHANGE},
)
async def undo_enrichment_run(
    run_id: RunId,
    use_case: Annotated[UndoEnrichmentRun, Depends(get_undo_run_use_case)],
    actor: _ActorDep,
) -> UndoRunResponse:
    """Take back what a run that is over did, bar anything changed since.

    The links it made are removed, and what an enrich run wrote into items is put back.
    """
    undone = await use_case.handle(EnrichmentRunCommand(run_id=run_id), actor)
    return UndoRunResponse(removed=undone.removed, restored=undone.restored)


@router.post(
    "/{run_id}/items/{item_id}/dismiss",
    response_model=RunResponse,
    operation_id="dismiss_enrichment_run_item",
    responses={**_NOT_FOUND},
)
async def dismiss_enrichment_run_item(
    run_id: RunId,
    item_id: NodeId,
    use_case: Annotated[DismissRunItem, Depends(get_dismiss_run_item_use_case)],
    actor: _ActorDep,
) -> RunResponse:
    """Take an item off a run's review list."""
    command = DismissRunItemCommand(run_id=run_id, item_id=item_id)
    return RunResponse.from_domain(await use_case.handle(command, actor))
