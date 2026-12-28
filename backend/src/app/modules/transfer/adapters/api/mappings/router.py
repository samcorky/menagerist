"""Column mappings kept by name, to read the same kind of CSV again."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from starlette.requests import Request
from starlette.responses import Response

from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.http.conditional_request import (
    ConditionalGetDep,
    ConditionalPatchDep,
)
from app.entrypoints.api.shared.http.http_headers import (
    conditional_get_responses,
    conditional_patch_responses,
    paging_responses,
    set_page_headers,
)
from app.entrypoints.api.shared.http.parameters import SearchPageParams
from app.entrypoints.api.shared.http.problem_response import error_response
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.transfer.adapters.api.dependencies import (
    get_create_saved_mapping_use_case,
    get_delete_saved_mapping_use_case,
    get_get_saved_mapping_use_case,
    get_list_saved_mappings_use_case,
    get_update_saved_mapping_use_case,
)
from app.modules.transfer.adapters.api.mappings.schemas import (
    CreateSavedMappingRequest,
    SavedMappingResponse,
    UpdateSavedMappingRequest,
)
from app.modules.transfer.application.saved_mappings import (
    CreateSavedMapping,
    DeleteSavedMapping,
    GetSavedMapping,
    ListSavedMappings,
    ListSavedMappingsQuery,
    SavedMappingQuery,
    SavedMappingSort,
    UpdateSavedMapping,
)
from app.modules.transfer.domain.errors import (
    InvalidSavedMappingError,
    SavedMappingNotFoundError,
)
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ConflictError

router = APIRouter(
    prefix="/imports/mappings", tags=["Imports"], route_class=PermissionAwareRoute
)

_NOT_FOUND = error_response(
    SavedMappingNotFoundError,
    detail="You have no saved mapping 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e40.",
)
_INVALID = error_response(
    InvalidSavedMappingError,
    detail="A mapping's name must be 1 to 100 characters.",
)
_NAME_TAKEN = error_response(
    ConflictError,
    detail="You already have a mapping called 'Discogs export' for this item type.",
)

MappingId = Annotated[uuid.UUID, Path(description="The saved mapping's id.")]
CurrentActor = Annotated[Actor, Depends(get_current_actor)]
Getting = Annotated[GetSavedMapping, Depends(get_get_saved_mapping_use_case)]


@router.post(
    "",
    response_model=SavedMappingResponse,
    status_code=201,
    operation_id="create_saved_mapping",
    responses={**_INVALID, **_NAME_TAKEN},
)
async def create_saved_mapping(
    payload: CreateSavedMappingRequest,
    use_case: Annotated[CreateSavedMapping, Depends(get_create_saved_mapping_use_case)],
    actor: CurrentActor,
) -> SavedMappingResponse:
    """Keep a CSV import's mapping under a name, to use for files like it.

    It keeps where each column goes, the connected columns, the list separator, the
    date order and the column that recognises rows imported before. A name you
    already use for the item type is a 409, ignoring case.
    """
    return SavedMappingResponse.from_domain(
        await use_case.handle(payload.to_command(), actor)
    )


@router.get(
    "",
    response_model=list[SavedMappingResponse],
    operation_id="list_saved_mappings",
    responses={**paging_responses("Saved mappings")},
)
async def list_saved_mappings(
    use_case: Annotated[ListSavedMappings, Depends(get_list_saved_mappings_use_case)],
    actor: CurrentActor,
    request: Request,
    response: Response,
    page: Annotated[SearchPageParams[SavedMappingSort], Query()],
    item_type: Annotated[
        str | None, Query(description="Keep one item type's only.", max_length=200)
    ] = None,
) -> list[SavedMappingResponse]:
    """List your saved mappings. `q` keeps those whose name contains it."""
    result = await use_case.handle(
        ListSavedMappingsQuery(
            after=page.cursor,
            limit=page.limit,
            sort=page.first_sort,
            order=page.first_order,
            then_by=page.then_by,
            q=page.q,
            item_type=item_type,
        ),
        actor,
    )
    set_page_headers(request, response, result)
    return [SavedMappingResponse.from_domain(m) for m in result.items]


@router.get(
    "/{mapping_id}",
    response_model=SavedMappingResponse,
    operation_id="get_saved_mapping",
    openapi_extra={"x-caller": "API clients reading one saved mapping."},
    responses={**conditional_get_responses(), **_NOT_FOUND},
)
async def get_saved_mapping(
    mapping_id: MappingId,
    use_case: Getting,
    actor: CurrentActor,
    cond: ConditionalGetDep,
) -> SavedMappingResponse | Response:
    """Fetch one of your saved mappings."""
    mapping = await use_case.handle(SavedMappingQuery(mapping_id=mapping_id), actor)
    if earlier := cond.check_get(mapping):
        return earlier
    return SavedMappingResponse.from_domain(mapping)


@router.patch(
    "/{mapping_id}",
    response_model=SavedMappingResponse,
    operation_id="update_saved_mapping",
    responses={
        **conditional_patch_responses(),
        **_NOT_FOUND,
        **_INVALID,
        **_NAME_TAKEN,
    },
)
async def update_saved_mapping(
    mapping_id: MappingId,
    payload: UpdateSavedMappingRequest,
    get_usecase: Getting,
    use_case: Annotated[UpdateSavedMapping, Depends(get_update_saved_mapping_use_case)],
    cond: ConditionalPatchDep,
    actor: CurrentActor,
) -> SavedMappingResponse | Response:
    """Rename a saved mapping, or keep new settings in it in place of the old."""
    current = await get_usecase.handle(SavedMappingQuery(mapping_id=mapping_id), actor)
    if earlier := cond.check_patch(current):
        return earlier
    mapping = await use_case.handle(payload.to_command(mapping_id), actor)
    cond.set_response_etag(mapping)
    return SavedMappingResponse.from_domain(mapping)


@router.delete(
    "/{mapping_id}",
    status_code=204,
    operation_id="delete_saved_mapping",
    responses=_NOT_FOUND,
)
async def delete_saved_mapping(
    mapping_id: MappingId,
    use_case: Annotated[DeleteSavedMapping, Depends(get_delete_saved_mapping_use_case)],
    actor: CurrentActor,
) -> None:
    """Delete one of your saved mappings. Imports made with it are untouched."""
    await use_case.handle(SavedMappingQuery(mapping_id=mapping_id), actor)
