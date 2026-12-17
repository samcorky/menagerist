import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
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
    EdgeId,
    NewestFirstSearchPageParams,
    SearchPageParams,
)
from app.entrypoints.api.shared.http.problem_response import error_response
from app.entrypoints.api.shared.http.rate_limit import (
    RATE_LIMITED_RESPONSE,
    RateLimitBucket,
    rate_limited,
)
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.graph.adapters.api.dependencies import (
    get_create_edge_use_case,
    get_create_edges_use_case,
    get_delete_edge_use_case,
    get_get_edge_use_case,
    get_list_deleted_edges_use_case,
    get_list_edges_use_case,
    get_purge_deleted_edge_use_case,
    get_restore_edge_use_case,
    get_search_edges_use_case,
    get_update_edge_use_case,
)
from app.modules.graph.adapters.api.edge.schemas import (
    CreateEdgeRequest,
    CreateEdgesRequest,
    CreateEdgesResponse,
    DeletedEdgeResponse,
    EdgeResponse,
    EdgeSearchRequest,
    EdgeSearchResponse,
    UpdateEdgeRequest,
)
from app.modules.graph.application.create_edge import CreateEdge
from app.modules.graph.application.create_edges import CreateEdges
from app.modules.graph.application.delete_edge import DeleteEdge, DeleteEdgeCommand
from app.modules.graph.application.get_edge import GetEdge, GetEdgeQuery
from app.modules.graph.application.list_deleted_edges import (
    DeletedEdgeSort,
    ListDeletedEdges,
    ListDeletedEdgesQuery,
)
from app.modules.graph.application.list_edges import EdgeSort, ListEdges, ListEdgesQuery
from app.modules.graph.application.purge_deleted_edge import (
    PurgeDeletedEdge,
    PurgeDeletedEdgeCommand,
)
from app.modules.graph.application.restore_edge import RestoreEdge, RestoreEdgeCommand
from app.modules.graph.application.search_edges import SearchEdges, SearchEdgesQuery
from app.modules.graph.application.update_edge import UpdateEdge
from app.modules.graph.domain.errors import (
    ConnectionEndMissingError,
    EdgeNotFoundError,
    EdgeTypeDeletedError,
    NodeNotFoundError,
)
from app.modules.graph.domain.query import InvalidQueryError
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ValidationError

router = APIRouter(prefix="/edges", tags=["Edges"], route_class=PermissionAwareRoute)


@router.post(
    "",
    response_model=EdgeResponse,
    status_code=201,
    operation_id="create_edge",
    responses={
        **error_response(ValidationError, detail="type must be provided"),
        **error_response(
            NodeNotFoundError,
            detail="Node 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10 not found",
        ),
    },
)
async def create_edge(
    payload: CreateEdgeRequest,
    use_case: Annotated[CreateEdge, Depends(get_create_edge_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> EdgeResponse:
    """Create a new edge between two existing node."""
    edge = await use_case.handle(payload.to_command(), actor)
    return EdgeResponse.from_domain(edge)


@router.post(
    "/batch",
    response_model=CreateEdgesResponse,
    status_code=201,
    operation_id="create_edges",
    responses={
        **error_response(ValidationError, detail="type must be provided"),
        **error_response(
            NodeNotFoundError,
            detail="Node 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10 not found",
        ),
    },
)
async def create_edges(
    payload: CreateEdgesRequest,
    use_case: Annotated[CreateEdges, Depends(get_create_edges_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> CreateEdgesResponse:
    """Connect one source to several targets at once, skipping existing connections.

    With `reverse`, each target connects to the source instead, so many items can
    be connected to one. Either way, the source appearing among the targets is a
    400: an item cannot be connected to itself.
    """
    result = await use_case.handle(payload.to_command(), actor)
    return CreateEdgesResponse(
        created=[EdgeResponse.from_domain(edge) for edge in result.created],
        skipped=result.skipped,
    )


_DELETED_HEADERS: dict[int | str, dict[str, Any]] = {
    200: {
        "headers": {
            "Link": {
                "description": "RFC 8288 next-page cursor. Absent on last page.",
                "schema": {"type": "string"},
            },
            "Total-Count": {
                "description": "Removed connections in total.",
                "schema": {"type": "integer"},
            },
        },
        "links": {
            "RestoreEdge": {
                "operationId": "restore_edge",
                "parameters": {"edge_id": "$response.body#/0/id"},
                "description": "Restore the most recently removed one in this list.",
            },
            "PurgeEdge": {
                "operationId": "purge_edge",
                "parameters": {"edge_id": "$response.body#/0/id"},
                "description": "Permanently delete the most recently removed one.",
            },
        },
    }
}


@router.get(
    "/deleted",
    response_model=list[DeletedEdgeResponse],
    operation_id="list_deleted_edges",
    responses=_DELETED_HEADERS,
)
async def list_deleted_edges(
    use_case: Annotated[ListDeletedEdges, Depends(get_list_deleted_edges_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    request: Request,
    response: Response,
    page: Annotated[NewestFirstSearchPageParams[DeletedEdgeSort], Query()],
) -> list[DeletedEdgeResponse]:
    """List your removed connections, newest removed first unless `order` says."""
    result = await use_case.handle(
        ListDeletedEdgesQuery(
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
    return [DeletedEdgeResponse.from_domain(edge) for edge in result.items]


@router.post(
    "/{edge_id}/restore",
    response_model=EdgeResponse,
    operation_id="restore_edge",
    responses={
        **error_response(
            EdgeNotFoundError,
            detail="Edge 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e11 not found",
        ),
        **error_response(
            ConnectionEndMissingError, detail="Restore the item 'Alien' first."
        ),
        **error_response(
            EdgeTypeDeletedError,
            detail=(
                "The connection type 'bought-from' has been deleted. "
                + "Create a connection type with that slug, then try again."
            ),
        ),
    },
)
async def restore_edge(
    edge_id: EdgeId,
    use_case: Annotated[RestoreEdge, Depends(get_restore_edge_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> EdgeResponse:
    """Bring a removed connection back, with the details it had.

    This is a 409 while either item is deleted, or if its connection type has been
    deleted since.
    """
    edge = await use_case.handle(RestoreEdgeCommand(edge_id=edge_id), actor)
    return EdgeResponse.from_domain(edge)


@router.delete(
    "/{edge_id}/purge",
    status_code=204,
    operation_id="purge_edge",
    responses=error_response(
        EdgeNotFoundError,
        detail="Edge 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e11 not found",
    ),
)
async def purge_edge(
    edge_id: EdgeId,
    use_case: Annotated[PurgeDeletedEdge, Depends(get_purge_deleted_edge_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Permanently delete a removed connection. This cannot be undone.

    A connection that has not been removed is a 404.
    """
    await use_case.handle(PurgeDeletedEdgeCommand(edge_id=edge_id), actor)


@router.get(
    "/{edge_id}",
    response_model=EdgeResponse,
    operation_id="get_edge",
    responses={
        **conditional_get_responses(),
        **error_response(
            EdgeNotFoundError,
            detail="Edge 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e11 not found",
        ),
    },
)
async def get_edge(
    edge_id: EdgeId,
    use_case: Annotated[GetEdge, Depends(get_get_edge_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    cond: ConditionalGetDep,
) -> EdgeResponse | Response:
    """Fetch a single edge by id."""
    edge = await use_case.handle(GetEdgeQuery(edge_id=edge_id), actor)
    if earlier := cond.check_get(edge):
        return earlier
    return EdgeResponse.from_domain(edge)


@router.get(
    "",
    response_model=list[EdgeResponse],
    operation_id="list_edges",
    responses={**paging_responses("Connections")},
)
async def list_edges(
    use_case: Annotated[ListEdges, Depends(get_list_edges_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    request: Request,
    response: Response,
    page: Annotated[SearchPageParams[EdgeSort], Query()],
    node_id: Annotated[
        uuid.UUID | None,
        Query(description="Keep connections to or from the item with this id."),
    ] = None,
    type: Annotated[
        str | None,
        Query(description="Keep connections of the type with this slug."),
    ] = None,
    source_id: Annotated[
        uuid.UUID | None,
        Query(description="Keep connections that start at the item with this id."),
    ] = None,
    target_id: Annotated[
        uuid.UUID | None,
        Query(description="Keep connections that end at the item with this id."),
    ] = None,
) -> list[EdgeResponse]:
    """List edges, by id unless sorted, optionally of one item, type or end."""
    result = await use_case.handle(
        ListEdgesQuery(
            after=page.cursor,
            limit=page.limit,
            sort=page.first_sort,
            order=page.first_order,
            then_by=page.then_by,
            q=page.q,
            node_id=node_id,
            type_slug=type,
            source_id=source_id,
            target_id=target_id,
        ),
        actor,
    )
    set_page_headers(request, response, result)
    return [EdgeResponse.from_domain(edge) for edge in result.items]


@router.post(
    "/search",
    response_model=EdgeSearchResponse,
    operation_id="search_edges",
    dependencies=[Depends(rate_limited(RateLimitBucket.SEARCH))],
    responses={
        **RATE_LIMITED_RESPONSE,
        **error_response(
            InvalidQueryError,
            detail="where.children[0]: Not something a connection has.",
        ),
    },
)
async def search_edges(
    body: EdgeSearchRequest,
    use_case: Annotated[SearchEdges, Depends(get_search_edges_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> EdgeSearchResponse:
    """Search connections with a condition tree, paged by cursor.

    `query` is `{"v": 1, "where": <group>, "sort": [...]}` as for
    `POST /nodes/search`. A condition is on a field of a connection type (it names
    that `type` and counts only on connections of it or a subtype; place
    conditions `near`, `within` and `in_area` work on a location field), a
    `text` (the type, the details or an end item's name) or a `type` (a
    connection type and its subtypes). The sort is
    `created`, `updated`, `field` (a connection type's field) or `distance` (from
    a point to a location field). A condition that refers to a removed field
    matches nothing and is reported in `warnings`. A malformed query, or one
    about anything but a connection's fields, is a 400 whose `detail` names the
    JSON path.
    """
    result = await use_case.handle(
        SearchEdgesQuery(
            query=body.query,
            limit=body.limit,
            cursor=body.cursor,
            node_id=body.node_id,
        ),
        actor,
    )
    return EdgeSearchResponse.from_result(result)


@router.patch(
    "/{edge_id}",
    response_model=EdgeResponse,
    operation_id="update_edge",
    responses={
        **conditional_patch_responses(),
        **error_response(
            EdgeNotFoundError,
            detail="Edge 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e11 not found",
        ),
    },
)
async def update_edge(
    edge_id: EdgeId,
    payload: UpdateEdgeRequest,
    update_use_case: Annotated[UpdateEdge, Depends(get_update_edge_use_case)],
    get_use_case: Annotated[GetEdge, Depends(get_get_edge_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    cond: ConditionalPatchDep,
) -> EdgeResponse | Response:
    """Update an edge's editable fields."""
    current = await get_use_case.handle(GetEdgeQuery(edge_id=edge_id), actor)
    if earlier := cond.check_patch(current):
        return earlier
    edge = await update_use_case.handle(payload.to_command(edge_id), actor)
    cond.set_response_etag(edge)
    return EdgeResponse.from_domain(edge)


@router.delete(
    "/{edge_id}",
    status_code=204,
    operation_id="delete_edge",
    responses=error_response(
        EdgeNotFoundError,
        detail="Edge 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e11 not found",
    ),
)
async def delete_edge(
    edge_id: EdgeId,
    use_case: Annotated[DeleteEdge, Depends(get_delete_edge_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Soft-delete an edge."""
    await use_case.handle(DeleteEdgeCommand(edge_id=edge_id), actor)
