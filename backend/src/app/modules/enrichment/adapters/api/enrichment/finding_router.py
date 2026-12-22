"""Routes over what scans of a collection found."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.http.problem_response import error_response
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.enrichment.adapters.api.enrichment.finding_schemas import (
    FINDING_EXAMPLE,
    CollectionFindingResponse,
)
from app.modules.enrichment.adapters.api.enrichment.run_schemas import (
    RUN_EXAMPLE,
    RunResponse,
)
from app.modules.enrichment.adapters.api.run_dependencies import (
    get_dismiss_finding_use_case,
    get_list_findings_use_case,
    get_restore_finding_use_case,
    get_start_scan_use_case,
)
from app.modules.enrichment.application.collection_findings import (
    CollectionFindingCommand,
    DismissCollectionFinding,
    ListCollectionFindings,
    ListCollectionFindingsQuery,
    RestoreCollectionFinding,
    StartCollectionScan,
    StartCollectionScanCommand,
)
from app.modules.enrichment.domain.errors import FindingNotFoundError
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ValidationError

router = APIRouter(
    prefix="/enrichment/findings",
    tags=["Enrichment"],
    route_class=PermissionAwareRoute,
)

FindingId = Annotated[uuid.UUID, Path(description="The finding's id.")]
_ActorDep = Annotated[Actor, Depends(get_current_actor)]
_NOT_FOUND = error_response(FindingNotFoundError, detail="Finding not found.")
_NOTHING_MATCHED = error_response(
    ValidationError, detail="Match some items to a source first."
)


@router.get(
    "",
    response_model=list[CollectionFindingResponse],
    operation_id="list_collection_findings",
    responses={200: {"content": {"application/json": {"example": [FINDING_EXAMPLE]}}}},
)
async def list_collection_findings(
    use_case: Annotated[ListCollectionFindings, Depends(get_list_findings_use_case)],
    actor: _ActorDep,
    dismissed: Annotated[
        bool,
        Query(description="Whether to list those you set aside rather than the rest."),
    ] = False,
) -> list[CollectionFindingResponse]:
    """List what scans of your collection found, the biggest gaps first."""
    findings = await use_case.handle(
        ListCollectionFindingsQuery(dismissed=dismissed), actor
    )
    return [CollectionFindingResponse.from_domain(finding) for finding in findings]


@router.post(
    "/scan",
    status_code=202,
    response_model=RunResponse,
    operation_id="start_collection_scan",
    responses={
        202: {"content": {"application/json": {"example": RUN_EXAMPLE}}},
        **_NOTHING_MATCHED,
    },
)
async def start_collection_scan(
    use_case: Annotated[StartCollectionScan, Depends(get_start_scan_use_case)],
    actor: _ActorDep,
) -> RunResponse:
    """Scan the items you have matched to a source for gaps, in the background.

    Each item's sources are asked what is linked to its record (the collection a film
    is part of, its director, a book's author) and what you have of those. A gap is
    kept when you have at least two of a group and not all. Nothing in your items
    changes. It is a run like any other: it can be paused, resumed and cancelled.
    """
    run = await use_case.handle(StartCollectionScanCommand(), actor)
    return RunResponse.from_domain(run)


@router.post(
    "/{finding_id}/dismiss",
    response_model=CollectionFindingResponse,
    operation_id="dismiss_collection_finding",
    responses={
        200: {"content": {"application/json": {"example": FINDING_EXAMPLE}}},
        **_NOT_FOUND,
    },
)
async def dismiss_collection_finding(
    finding_id: FindingId,
    use_case: Annotated[
        DismissCollectionFinding, Depends(get_dismiss_finding_use_case)
    ],
    actor: _ActorDep,
) -> CollectionFindingResponse:
    """Set a finding aside. A later scan refreshes it but does not bring it back."""
    finding = await use_case.handle(
        CollectionFindingCommand(finding_id=finding_id), actor
    )
    return CollectionFindingResponse.from_domain(finding)


@router.post(
    "/{finding_id}/restore",
    response_model=CollectionFindingResponse,
    operation_id="restore_collection_finding",
    responses={
        200: {"content": {"application/json": {"example": FINDING_EXAMPLE}}},
        **_NOT_FOUND,
    },
)
async def restore_collection_finding(
    finding_id: FindingId,
    use_case: Annotated[
        RestoreCollectionFinding, Depends(get_restore_finding_use_case)
    ],
    actor: _ActorDep,
) -> CollectionFindingResponse:
    """Bring a finding you set aside back."""
    finding = await use_case.handle(
        CollectionFindingCommand(finding_id=finding_id), actor
    )
    return CollectionFindingResponse.from_domain(finding)
