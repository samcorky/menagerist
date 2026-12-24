import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path

from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.http.problem_response import error_response
from app.entrypoints.api.shared.http.rate_limit import (
    RATE_LIMITED_RESPONSE,
    RateLimitBucket,
    rate_limited,
)
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.transfer.adapters.api.bundle.schemas import (
    BUNDLE_EXAMPLE,
    IMPORT_PLAN_EXAMPLE,
    IMPORT_RESULT_EXAMPLE,
    BundleFile,
    BundleFileResponse,
    CollectionExportOptionsResponse,
    ExportBundleBody,
    ImportPlanResponse,
    ImportResultResponse,
)
from app.modules.transfer.adapters.api.dependencies import (
    get_collection_export_options_use_case,
    get_export_bundle_use_case,
    get_import_bundle_use_case,
    get_plan_bundle_import_use_case,
)
from app.modules.transfer.application.bundle_files import (
    BundleFileRequest,
    CollectionExportOptionsQuery,
    ExportBundle,
    ExportBundleQuery,
    GetCollectionExportOptions,
    ImportBundle,
    PlanBundleImport,
)
from app.modules.transfer.domain.errors import InvalidBundleError
from app.shared_kernel.actor import Actor

router = APIRouter(
    prefix="/bundles", tags=["Bundles"], route_class=PermissionAwareRoute
)

_INVALID = error_response(
    InvalidBundleError, detail="presets[0] needs definition, kind"
)


def _example(example: dict[str, Any]) -> dict[str, Any]:
    """Document `example` as the success response body."""
    return {"content": {"application/json": {"example": example}}}


@router.post(
    "/import/plan",
    response_model=ImportPlanResponse,
    operation_id="plan_bundle_import",
    dependencies=[Depends(rate_limited(RateLimitBucket.IMPORTS))],
    responses={
        200: _example(IMPORT_PLAN_EXAMPLE),
        **_INVALID,
        **RATE_LIMITED_RESPONSE,
    },
)
async def plan_bundle_import(
    payload: BundleFile,
    use_case: Annotated[PlanBundleImport, Depends(get_plan_bundle_import_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> ImportPlanResponse:
    """See what importing a file would do, without importing anything.

    Each thing in the file is `create`, or `unchanged` with the reason: you already
    have one the same, it repeats one earlier in the file, or the name is taken. A
    file the import would refuse is refused here in the same way.
    """
    plan = await use_case.handle(BundleFileRequest(data=payload.data()), actor)
    return ImportPlanResponse.from_domain(plan)


@router.post(
    "/import",
    response_model=ImportResultResponse,
    operation_id="import_bundle",
    dependencies=[Depends(rate_limited(RateLimitBucket.IMPORTS))],
    responses={
        200: _example(IMPORT_RESULT_EXAMPLE),
        **_INVALID,
        **RATE_LIMITED_RESPONSE,
    },
)
async def import_bundle(
    payload: BundleFile,
    use_case: Annotated[ImportBundle, Depends(get_import_bundle_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> ImportResultResponse:
    """Import a file, such as a `menagerist-bundle` of saved fields.

    What you already have is skipped and counted. This does exactly what
    `POST /bundles/import/plan` says it will.
    """
    applied = await use_case.handle(BundleFileRequest(data=payload.data()), actor)
    return ImportResultResponse.from_domain(applied)


@router.post(
    "/export",
    response_model=BundleFileResponse,
    operation_id="export_bundle",
    responses={200: _example(BUNDLE_EXAMPLE), **_INVALID},
)
async def export_bundle(
    payload: ExportBundleBody,
    use_case: Annotated[ExportBundle, Depends(get_export_bundle_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> dict[str, Any]:
    """Export saved lists, types, items and collections as a file to import again.

    Choose at least one of the five kinds. In a `menagerist-bundle` file each
    `ref` is the id, so the same thing has the same ref in every file. A type
    brings the saved lists its fields use, an item brings its type and the
    connections between the items chosen, and a manual collection brings its items,
    so the file imports on its own; the file is `version` 3. `item_query` exports
    every item a search finds. There is no limit on how much can be exported, and a
    file imports up to 50,000 items. It is a `POST` as a search or a long list of
    ids does not fit in an address.
    """
    return await use_case.handle(
        ExportBundleQuery(
            preset_ids=payload.preset_ids,
            item_type_ids=payload.item_type_ids,
            relationship_type_ids=payload.relationship_type_ids,
            item_ids=payload.item_ids,
            item_query=payload.item_query,
            collection_ids=payload.collection_ids,
            snapshot_collection_ids=payload.snapshot_collection_ids,
            format=payload.format,
        ),
        actor,
    )


@router.get(
    "/export/collections/{collection_id}/options",
    response_model=CollectionExportOptionsResponse,
    operation_id="get_collection_export_options",
)
async def get_collection_export_options(
    collection_id: Annotated[
        uuid.UUID, Path(description="The collection to say how to export.")
    ],
    use_case: Annotated[
        GetCollectionExportOptions, Depends(get_collection_export_options_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> CollectionExportOptionsResponse:
    """Say how a collection can be exported, before choosing.

    A smart collection can go as its conditions or as a snapshot of what it holds
    now. If its conditions cannot go in a file (for example, one is "in another
    collection"), `definition_problem` says why and only a snapshot is open.
    """
    options = await use_case.handle(
        CollectionExportOptionsQuery(collection_id=collection_id), actor
    )
    return CollectionExportOptionsResponse.from_domain(options)
