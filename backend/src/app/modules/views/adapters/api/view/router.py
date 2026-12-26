import hashlib
import json
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query
from starlette.requests import Request
from starlette.responses import Response

from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.http.conditional_request import (
    ConditionalGetDep,
    ConditionalPatchDep,
)
from app.entrypoints.api.shared.http.http_headers import (
    LINK_DESCRIPTION,
    conditional_get_responses,
    conditional_patch_responses,
    paging_responses,
    set_page_headers,
)
from app.entrypoints.api.shared.http.parameters import (
    NewestFirstSearchPageParams,
    SearchPageParams,
)
from app.entrypoints.api.shared.http.problem_response import error_response
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.views.adapters.api.dependencies import (
    get_create_view_use_case,
    get_delete_view_use_case,
    get_get_view_use_case,
    get_list_deleted_views_use_case,
    get_list_views_use_case,
    get_purge_deleted_view_use_case,
    get_restore_view_use_case,
    get_update_view_use_case,
)
from app.modules.views.adapters.api.view.schemas import (
    CreateViewRequest,
    DeletedViewResponse,
    UpdateViewRequest,
    ViewResponse,
)
from app.modules.views.application.create_view import CreateView
from app.modules.views.application.delete_view import DeleteView, DeleteViewCommand
from app.modules.views.application.get_view import CheckedView, GetView, GetViewQuery
from app.modules.views.application.list_deleted_views import (
    DeletedViewSort,
    ListDeletedViews,
    ListDeletedViewsQuery,
)
from app.modules.views.application.list_views import ListViews, ListViewsQuery, ViewSort
from app.modules.views.application.purge_deleted_view import (
    PurgeDeletedView,
    PurgeDeletedViewCommand,
)
from app.modules.views.application.restore_view import RestoreView, RestoreViewCommand
from app.modules.views.application.update_view import UpdateView
from app.modules.views.domain.errors import InvalidViewError, ViewNotFoundError
from app.modules.views.domain.view import ViewKind
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ConflictError

router = APIRouter(prefix="/views", tags=["Views"], route_class=PermissionAwareRoute)

_NOT_FOUND = error_response(
    ViewNotFoundError, detail="View 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e40 not found"
)
_INVALID = error_response(
    InvalidViewError, detail="A view name must be 1 to 120 characters."
)
_SLUG_TAKEN = error_response(
    ConflictError, detail="A view with slug 'ridley-scott' already exists"
)
_DELETED_HEADERS: dict[int | str, dict[str, Any]] = {
    200: {
        "headers": {
            "Link": {"description": LINK_DESCRIPTION, "schema": {"type": "string"}},
            "Total-Count": {
                "description": "Deleted views in total. Always exact.",
                "schema": {"type": "integer"},
            },
        },
        "links": {
            "RestoreView": {
                "operationId": "restore_view",
                "parameters": {"view_id": "$response.body#/0/id"},
                "description": "Restore the most recently deleted one in this list.",
            },
            "PurgeView": {
                "operationId": "purge_view",
                "parameters": {"view_id": "$response.body#/0/id"},
                "description": "Permanently delete the most recently deleted one.",
            },
        },
    }
}

IdOrSlug = Annotated[
    str,
    Path(
        description=(
            "The view's id (a UUID) or its slug. A slug is looked up among your own "
            + "views."
        ),
        examples=["01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e40", "ridley-scott"],
    ),
]
DeletedId = Annotated[uuid.UUID, Path(description="The deleted view's id.")]
CurrentActor = Annotated[Actor, Depends(get_current_actor)]
Getting = Annotated[GetView, Depends(get_get_view_use_case)]


def _etag_extra(checked: CheckedView) -> str:
    """The warnings, which change as fields do without moving `updated_at`."""
    warnings = sorted([w.path, w.message] for w in checked.warnings)
    return hashlib.sha256(json.dumps(warnings).encode()).hexdigest()[:16]


@router.post(
    "",
    response_model=ViewResponse,
    status_code=201,
    operation_id="create_view",
    responses={**_SLUG_TAKEN, **_INVALID},
)
async def create_view(
    payload: CreateViewRequest,
    use_case: Annotated[CreateView, Depends(get_create_view_use_case)],
    get_usecase: Getting,
    actor: CurrentActor,
) -> ViewResponse:
    """Save a view. The slug is derived from the name unless given.

    `setup.kind` says which page of Explore it opens and what else it holds. A filter
    that is not a search query is a 400.
    """
    view = await use_case.handle(payload.to_command(), actor)
    return ViewResponse.from_checked(
        await get_usecase.handle(GetViewQuery(id_or_slug=view.id), actor)
    )


@router.get(
    "",
    response_model=list[ViewResponse],
    operation_id="list_views",
    responses={**paging_responses("Views")},
)
async def list_views(
    use_case: Annotated[ListViews, Depends(get_list_views_use_case)],
    actor: CurrentActor,
    request: Request,
    response: Response,
    page: Annotated[SearchPageParams[ViewSort], Query()],
    kind: Annotated[ViewKind | None, Query(description="Keep one kind only.")] = None,
) -> list[ViewResponse]:
    """List your saved views. `q` keeps those whose name contains it."""
    result = await use_case.handle(
        ListViewsQuery(
            after=page.cursor,
            limit=page.limit,
            sort=page.first_sort,
            order=page.first_order,
            then_by=page.then_by,
            q=page.q,
            kind=kind,
        ),
        actor,
    )
    set_page_headers(request, response, result)
    return [ViewResponse.from_domain(view) for view in result.items]


@router.get(
    "/deleted",
    response_model=list[DeletedViewResponse],
    operation_id="list_deleted_views",
    responses=_DELETED_HEADERS,
)
async def list_deleted_views(
    use_case: Annotated[ListDeletedViews, Depends(get_list_deleted_views_use_case)],
    actor: CurrentActor,
    request: Request,
    response: Response,
    page: Annotated[NewestFirstSearchPageParams[DeletedViewSort], Query()],
) -> list[DeletedViewResponse]:
    """List your deleted views, newest deleted first unless told."""
    result = await use_case.handle(
        ListDeletedViewsQuery(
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
    return [DeletedViewResponse.from_domain(view) for view in result.items]


@router.get(
    "/{view_id}",
    response_model=ViewResponse,
    operation_id="get_view",
    responses={**conditional_get_responses(), **_NOT_FOUND},
)
async def get_view(
    view_id: IdOrSlug, use_case: Getting, actor: CurrentActor, cond: ConditionalGetDep
) -> ViewResponse | Response:
    """Fetch a single view by id or slug, with what no longer applies in it."""
    checked = await use_case.handle(GetViewQuery(id_or_slug=view_id), actor)
    # Warnings come and go without `updated_at`, so dates cannot 304.
    if earlier := cond.check_get(
        checked.view, _etag_extra(checked), honour_if_modified_since=False
    ):
        return earlier
    return ViewResponse.from_checked(checked)


@router.patch(
    "/{view_id}",
    response_model=ViewResponse,
    operation_id="update_view",
    responses={
        **conditional_patch_responses(),
        **_NOT_FOUND,
        **_INVALID,
        **_SLUG_TAKEN,
    },
)
async def update_view(
    view_id: IdOrSlug,
    payload: UpdateViewRequest,
    get_usecase: Getting,
    update_usecase: Annotated[UpdateView, Depends(get_update_view_use_case)],
    cond: ConditionalPatchDep,
    actor: CurrentActor,
) -> ViewResponse | Response:
    """Change a view's name, slug or setup.

    Give `slug` to set the link or `regenerate_slug` to rebuild it from the name, not
    both. The old slug stops working; the id always does. A `setup` replaces the last
    one whole, and cannot be for another kind.
    """
    current = await get_usecase.handle(GetViewQuery(id_or_slug=view_id), actor)
    if earlier := cond.check_patch(current.view, _etag_extra(current)):
        return earlier
    view = await update_usecase.handle(payload.to_command(current.view.id), actor)
    checked = await get_usecase.handle(GetViewQuery(id_or_slug=view.id), actor)
    cond.set_response_etag(checked.view, _etag_extra(checked))
    return ViewResponse.from_checked(checked)


@router.delete(
    "/{view_id}", status_code=204, operation_id="delete_view", responses=_NOT_FOUND
)
async def delete_view(
    view_id: IdOrSlug,
    get_usecase: Getting,
    use_case: Annotated[DeleteView, Depends(get_delete_view_use_case)],
    actor: CurrentActor,
) -> None:
    """Soft-delete a view. The items it shows are untouched."""
    found = await get_usecase.handle(GetViewQuery(id_or_slug=view_id), actor)
    await use_case.handle(DeleteViewCommand(view_id=found.view.id), actor)


@router.post(
    "/{view_id}/restore",
    response_model=ViewResponse,
    operation_id="restore_view",
    responses={
        **_NOT_FOUND,
        **error_response(
            ConflictError,
            detail=(
                "A view with slug 'ridley-scott' already exists. "
                + "Rename or delete it, then try again."
            ),
        ),
    },
)
async def restore_view(
    view_id: DeletedId,
    use_case: Annotated[RestoreView, Depends(get_restore_view_use_case)],
    get_usecase: Getting,
    actor: CurrentActor,
) -> ViewResponse:
    """Bring a deleted view back as it was.

    If a view you have since made uses its slug, this is a 409: rename or delete that
    one first. Takes the view's id only; a deleted view's slug does not resolve.
    """
    await use_case.handle(RestoreViewCommand(view_id=view_id), actor)
    return ViewResponse.from_checked(
        await get_usecase.handle(GetViewQuery(id_or_slug=view_id), actor)
    )


@router.delete(
    "/{view_id}/purge",
    status_code=204,
    operation_id="purge_view",
    responses=_NOT_FOUND,
)
async def purge_view(
    view_id: DeletedId,
    use_case: Annotated[PurgeDeletedView, Depends(get_purge_deleted_view_use_case)],
    actor: CurrentActor,
) -> None:
    """Permanently delete a view that is in your deleted views.

    This cannot be undone. A view that is not deleted is a 404. Needs a signed-in
    session: a personal access token cannot purge.
    """
    await use_case.handle(PurgeDeletedViewCommand(view_id=view_id), actor)
