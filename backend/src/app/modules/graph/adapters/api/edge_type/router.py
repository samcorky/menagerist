import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Query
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
from app.entrypoints.api.shared.http.parameters import (
    EdgeTypeId,
    FieldKey,
    NewestFirstPageParams,
    SearchPageParams,
    SubFieldKey,
)
from app.entrypoints.api.shared.http.problem_response import error_response
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.graph.adapters.api.attribute_schemas import AttributeUsageResponse
from app.modules.graph.adapters.api.dependencies import (
    get_count_edge_type_attribute_usage_use_case,
    get_create_edge_type_use_case,
    get_delete_edge_type_use_case,
    get_get_edge_type_use_case,
    get_list_edge_types_use_case,
    get_list_type_history_use_case,
    get_purge_edge_type_attribute_use_case,
    get_undo_type_change_use_case,
    get_undo_type_deletion_use_case,
    get_update_edge_type_use_case,
)
from app.modules.graph.adapters.api.edge_type.schemas import (
    CreateEdgeTypeRequest,
    EdgeTypeResponse,
    UpdateEdgeTypeRequest,
)
from app.modules.graph.adapters.api.node.schemas import (
    HistoryEntryResponse,
    UndoBulkRunResponse,
    UndoRequest,
    UndoResponse,
)
from app.modules.graph.application.count_edge_type_attribute_usage import (
    CountEdgeTypeAttributeUsage,
    CountEdgeTypeAttributeUsageQuery,
)
from app.modules.graph.application.create_edge_type import CreateEdgeType
from app.modules.graph.application.delete_edge_type import (
    DeleteEdgeType,
    DeleteEdgeTypeCommand,
)
from app.modules.graph.application.get_edge_type import GetEdgeType, GetEdgeTypeQuery
from app.modules.graph.application.list_edge_types import (
    EdgeTypeSort,
    ListEdgeTypes,
    ListEdgeTypesQuery,
)
from app.modules.graph.application.list_node_history import HistorySort
from app.modules.graph.application.list_type_history import (
    ListTypeHistory,
    ListTypeHistoryQuery,
)
from app.modules.graph.application.purge_edge_type_attribute import (
    PurgeEdgeTypeAttribute,
    PurgeEdgeTypeAttributeCommand,
)
from app.modules.graph.application.undo_type_change import (
    UndoTypeChange,
    UndoTypeChangeCommand,
)
from app.modules.graph.application.undo_type_deletion import (
    UndoTypeDeletion,
    UndoTypeDeletionCommand,
)
from app.modules.graph.application.update_edge_type import UpdateEdgeType
from app.modules.graph.domain.errors import (
    EdgeTypeInUseError,
    EdgeTypeNotFoundError,
    EdgeTypeSlugConflictError,
    HistoryEntryNotFoundError,
    NotUndoableError,
)
from app.modules.graph.domain.history import SubjectKind
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ForbiddenError

router = APIRouter(
    prefix="/edge-types", tags=["Edge Types"], route_class=PermissionAwareRoute
)


@router.post(
    "",
    response_model=EdgeTypeResponse,
    status_code=201,
    operation_id="create_edge_type",
    responses=error_response(
        EdgeTypeSlugConflictError,
        detail="EdgeType with slug 'directed-by' already exists",
    ),
)
async def create_edge_type(
    payload: CreateEdgeTypeRequest,
    use_case: Annotated[CreateEdgeType, Depends(get_create_edge_type_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> EdgeTypeResponse:
    """Create a new edge type."""
    edge_type = await use_case.handle(payload.to_command(), actor)
    return EdgeTypeResponse.from_domain(edge_type)


@router.get(
    "/{edge_type_id}",
    response_model=EdgeTypeResponse,
    operation_id="get_edge_type",
    openapi_extra={"x-caller": "API clients reading one connection type."},
    responses={
        **conditional_get_responses(),
        **error_response(
            EdgeTypeNotFoundError,
            detail="EdgeType 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
        ),
    },
)
async def get_edge_type(
    edge_type_id: EdgeTypeId,
    use_case: Annotated[GetEdgeType, Depends(get_get_edge_type_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    cond: ConditionalGetDep,
) -> EdgeTypeResponse | Response:
    """Fetch a single edge type by id."""
    edge_type = await use_case.handle(
        GetEdgeTypeQuery(edge_type_id=edge_type_id), actor
    )
    if earlier := cond.check_get(edge_type):
        return earlier
    return EdgeTypeResponse.from_domain(edge_type)


@router.get(
    "",
    response_model=list[EdgeTypeResponse],
    operation_id="list_edge_types",
    responses={**paging_responses("Connection types")},
)
async def list_edge_types(
    use_case: Annotated[ListEdgeTypes, Depends(get_list_edge_types_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    request: Request,
    response: Response,
    page: Annotated[SearchPageParams[EdgeTypeSort], Query()],
) -> list[EdgeTypeResponse]:
    """List edge types, by id unless sorted."""
    result = await use_case.handle(
        ListEdgeTypesQuery(
            after=page.cursor,
            limit=page.limit,
            sort=page.first_sort,
            order=page.first_order,
            then_by=page.then_by,
            q=page.q,
        ),
        actor,
    )
    set_page_headers(request, response, result)
    return [EdgeTypeResponse.from_domain(et) for et in result.items]


@router.patch(
    "/{edge_type_id}",
    response_model=EdgeTypeResponse,
    operation_id="update_edge_type",
    responses={
        **conditional_patch_responses(),
        **error_response(
            EdgeTypeNotFoundError,
            detail="EdgeType 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
        ),
    },
)
async def update_edge_type(
    edge_type_id: EdgeTypeId,
    payload: UpdateEdgeTypeRequest,
    get_usecase: Annotated[GetEdgeType, Depends(get_get_edge_type_use_case)],
    update_usecase: Annotated[UpdateEdgeType, Depends(get_update_edge_type_use_case)],
    cond: ConditionalPatchDep,
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> EdgeTypeResponse | Response:
    """Update an edge type's editable fields, its slug included."""
    current = await get_usecase.handle(
        GetEdgeTypeQuery(edge_type_id=edge_type_id), actor
    )
    if earlier := cond.check_patch(current):
        return earlier
    edge_type = await update_usecase.handle(payload.to_command(edge_type_id), actor)
    cond.set_response_etag(edge_type)
    return EdgeTypeResponse.from_domain(edge_type)


@router.delete(
    "/{edge_type_id}",
    status_code=204,
    operation_id="delete_edge_type",
    responses={
        **error_response(
            EdgeTypeNotFoundError,
            detail="EdgeType 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
        ),
        **error_response(
            EdgeTypeInUseError,
            detail="Edge type 'directed-by' is still used by one or more connections",
        ),
        **error_response(
            ForbiddenError, detail="You do not have permission to do this."
        ),
    },
)
async def delete_edge_type(
    edge_type_id: EdgeTypeId,
    use_case: Annotated[DeleteEdgeType, Depends(get_delete_edge_type_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Soft-delete an edge type."""
    await use_case.handle(DeleteEdgeTypeCommand(edge_type_id=edge_type_id), actor)


@router.get(
    "/{edge_type_id}/fields/{key}/usage",
    response_model=AttributeUsageResponse,
    operation_id="get_edge_type_attribute_usage",
    responses=error_response(
        EdgeTypeNotFoundError,
        detail="EdgeType 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
    ),
)
async def count_edge_type_attribute_usage(
    edge_type_id: EdgeTypeId,
    key: FieldKey,
    use_case: Annotated[
        CountEdgeTypeAttributeUsage,
        Depends(get_count_edge_type_attribute_usage_use_case),
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
    value: Annotated[
        str | None,
        Query(description="Count only connections where the field holds this value."),
    ] = None,
    sub_key: SubFieldKey = None,
) -> AttributeUsageResponse:
    """Count edges of this type holding `key`, optionally where it equals `value`.

    With `sub_key`, `key` names a group (table) property and this counts edges
    where any row of that array holds `sub_key`.
    """
    count = await use_case.handle(
        CountEdgeTypeAttributeUsageQuery(
            edge_type_id=edge_type_id, key=key, sub_key=sub_key, value=value
        ),
        actor,
    )
    return AttributeUsageResponse(count=count)


@router.delete(
    "/{edge_type_id}/fields/{key}",
    status_code=204,
    operation_id="purge_edge_type_attribute",
    responses={
        **error_response(
            EdgeTypeNotFoundError,
            detail="EdgeType 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
        ),
        **error_response(
            ForbiddenError, detail="You do not have permission to do this."
        ),
    },
)
async def purge_edge_type_attribute(
    edge_type_id: EdgeTypeId,
    key: FieldKey,
    use_case: Annotated[
        PurgeEdgeTypeAttribute, Depends(get_purge_edge_type_attribute_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
    sub_key: SubFieldKey = None,
) -> None:
    """Permanently remove `key` from every edge of this type (cannot be undone).

    With `sub_key`, `key` names a group (table) property and only `sub_key` is
    removed from each row of it, leaving the rest of the row in place.
    """
    await use_case.handle(
        PurgeEdgeTypeAttributeCommand(
            edge_type_id=edge_type_id, key=key, sub_key=sub_key
        ),
        actor,
    )


@router.get(
    "/{edge_type_id}/history",
    response_model=list[HistoryEntryResponse],
    operation_id="list_edge_type_history",
    responses={
        **paging_responses("Changes"),
        **error_response(
            EdgeTypeNotFoundError,
            detail="Edge type 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e30 not found",
        ),
    },
)
async def list_edge_type_history(
    edge_type_id: EdgeTypeId,
    use_case: Annotated[ListTypeHistory, Depends(get_list_type_history_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    request: Request,
    response: Response,
    page: Annotated[NewestFirstPageParams[HistorySort], Query()],
) -> list[HistoryEntryResponse]:
    """List the changes made to a connection type, newest first."""
    result = await use_case.handle(
        ListTypeHistoryQuery(
            subject_kind=SubjectKind.EDGE_TYPE,
            type_id=edge_type_id,
            after=page.cursor,
            limit=page.limit,
            sort=page.first_sort,
            order=page.first_order,
        ),
        actor,
    )
    set_page_headers(request, response, result)
    return [HistoryEntryResponse.from_domain(entry) for entry in result.items]


@router.post(
    "/{edge_type_id}/history/{history_entry_id}/undo",
    response_model=UndoResponse,
    operation_id="undo_edge_type_change",
    responses={
        **error_response(HistoryEntryNotFoundError, detail="History entry not found"),
        **error_response(
            NotUndoableError,
            detail="Only a change to a type's own fields can be undone",
        ),
    },
)
async def undo_edge_type_change(
    edge_type_id: EdgeTypeId,
    history_entry_id: Annotated[uuid.UUID, Path(description="The history entry's id.")],
    use_case: Annotated[UndoTypeChange, Depends(get_undo_type_change_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    body: Annotated[UndoRequest, Body()] = UndoRequest(),
) -> UndoResponse:
    """Put back what an earlier change to this type changed, where it still stands.

    The undo is a new change that names the one it undoes. A field that has changed
    again since is left alone and listed under `skipped`.
    """
    outcome = await use_case.handle(
        UndoTypeChangeCommand(
            subject_kind=SubjectKind.EDGE_TYPE,
            type_id=edge_type_id,
            entry_id=history_entry_id,
            fields=None if body.fields is None else tuple(body.fields),
        ),
        actor,
    )
    return UndoResponse.from_domain(outcome)


@router.post(
    "/{edge_type_id}/restore",
    response_model=UndoBulkRunResponse,
    operation_id="restore_edge_type",
    responses={
        **error_response(
            EdgeTypeNotFoundError,
            detail="Edge type 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e30 not found",
        ),
    },
)
async def restore_edge_type(
    edge_type_id: EdgeTypeId,
    use_case: Annotated[UndoTypeDeletion, Depends(get_undo_type_deletion_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> UndoBulkRunResponse:
    """Bring a deleted type back, with the items that lost it when it was deleted.

    The type goes first, then each item, so they can take it again. An item that
    changed since, or cannot be put back, is listed and does not stop the rest.
    """
    outcome = await use_case.handle(
        UndoTypeDeletionCommand(
            subject_kind=SubjectKind.EDGE_TYPE, type_id=edge_type_id
        ),
        actor,
    )
    return UndoBulkRunResponse.from_domain(outcome)
