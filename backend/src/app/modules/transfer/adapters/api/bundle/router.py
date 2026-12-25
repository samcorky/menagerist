import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Response
from fastapi.responses import StreamingResponse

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
    ExportArchiveBody,
    ExportArchivePlanResponse,
    ExportBundleBody,
    ImportPlanResponse,
    ImportResultResponse,
)
from app.modules.transfer.adapters.api.dependencies import (
    get_collection_export_options_use_case,
    get_export_bundle_archive_use_case,
    get_export_bundle_use_case,
    get_import_bundle_use_case,
    get_plan_bundle_archive_use_case,
    get_plan_bundle_import_use_case,
)
from app.modules.transfer.application.bundle_export import (
    ExportBundleArchive,
    ExportBundleArchiveQuery,
    PlanBundleArchive,
)
from app.modules.transfer.application.bundle_files import (
    BundleFileRequest,
    CollectionExportOptionsQuery,
    ExportBundle,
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
    return await use_case.handle(payload.to_query(), actor)


@router.post(
    "/export/archive/plan",
    response_model=ExportArchivePlanResponse,
    operation_id="plan_bundle_archive",
    responses={**_INVALID},
)
async def plan_bundle_archive(
    payload: ExportBundleBody,
    use_case: Annotated[PlanBundleArchive, Depends(get_plan_bundle_archive_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> ExportArchivePlanResponse:
    """Say how many pictures and files an export would take with it, and their size.

    Ask before `POST /bundles/export/archive`, which refuses what does not fit in one
    zip. `problem` says why.
    """
    return ExportArchivePlanResponse.from_domain(
        await use_case.handle(payload.to_query(), actor)
    )


@router.post(
    "/export/archive",
    operation_id="export_bundle_archive",
    response_class=Response,
    responses={
        200: {
            "description": "The zip.",
            "content": {
                "application/zip": {
                    "schema": {
                        "type": "string",
                        "format": "binary",
                        "description": "A zip of `bundle.json`, `manifest.json` and "
                        + "the originals under `media/`.",
                    }
                }
            },
        },
        **_INVALID,
    },
)
async def export_bundle_archive(
    payload: ExportArchiveBody,
    use_case: Annotated[
        ExportBundleArchive, Depends(get_export_bundle_archive_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> StreamingResponse:
    """Export as `POST /bundles/export` does, with the pictures and files, as a zip.

    It holds the originals of the items' and connections' files, each once, and what
    each is on. Photos lose where they were taken unless `remove_location` is false.
    Import it again by uploading it to `POST /imports/items`.
    """
    chunks = await use_case.handle(
        ExportBundleArchiveQuery(
            export=payload.to_query(), remove_location=payload.remove_location
        ),
        actor,
    )
    day = datetime.now(UTC).date().isoformat()
    return StreamingResponse(
        chunks,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="menagerist-{day}.zip"',
            "Cache-Control": "no-store",
        },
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
