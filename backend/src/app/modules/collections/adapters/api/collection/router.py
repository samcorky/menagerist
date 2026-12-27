import hashlib
import json
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Path, Query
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
    NewestFirstPageParams,
    NewestFirstSearchPageParams,
    NodeId,
    SearchPageParams,
)
from app.entrypoints.api.shared.http.problem_response import error_response
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.collections.adapters.api.collection.schemas import (
    AddItemsRequest,
    AddItemsResponse,
    CollectionCountResponse,
    CollectionHistoryEntryResponse,
    CollectionListEntry,
    CollectionResponse,
    CollectionUndoRequest,
    CollectionUndoResponse,
    CreateCollectionRequest,
    DeletedCollectionResponse,
    RemoveItemsRequest,
    UpdateCollectionRequest,
)
from app.modules.collections.adapters.api.dependencies import (
    CollectionIdPath,
    get_add_items_to_collection_use_case,
    get_count_collection_items_use_case,
    get_create_collection_use_case,
    get_delete_collection_use_case,
    get_get_collection_use_case,
    get_list_collection_history_use_case,
    get_list_collections_use_case,
    get_list_deleted_collections_use_case,
    get_purge_deleted_collection_use_case,
    get_remove_item_from_collection_use_case,
    get_remove_items_from_collection_use_case,
    get_restore_collection_use_case,
    get_undo_collection_change_use_case,
    get_update_collection_use_case,
)
from app.modules.collections.application.add_items_to_collection import (
    AddItemsToCollection,
    AddItemsToCollectionCommand,
)
from app.modules.collections.application.count_collection_items import (
    CountCollectionItems,
    CountCollectionItemsQuery,
)
from app.modules.collections.application.create_collection import CreateCollection
from app.modules.collections.application.delete_collection import (
    DeleteCollection,
    DeleteCollectionCommand,
)
from app.modules.collections.application.get_collection import (
    CollectionSummary,
    GetCollection,
    GetCollectionQuery,
)
from app.modules.collections.application.list_collection_history import (
    CollectionHistorySort,
    ListCollectionHistory,
    ListCollectionHistoryQuery,
)
from app.modules.collections.application.list_collections import (
    CollectionSort,
    ListCollections,
    ListCollectionsQuery,
)
from app.modules.collections.application.list_deleted_collections import (
    DeletedCollectionSort,
    ListDeletedCollections,
    ListDeletedCollectionsQuery,
)
from app.modules.collections.application.purge_deleted_collection import (
    PurgeDeletedCollection,
    PurgeDeletedCollectionCommand,
)
from app.modules.collections.application.remove_item_from_collection import (
    RemoveItemFromCollection,
    RemoveItemFromCollectionCommand,
)
from app.modules.collections.application.remove_items_from_collection import (
    RemoveItemsFromCollection,
    RemoveItemsFromCollectionCommand,
)
from app.modules.collections.application.restore_collection import (
    RestoreCollection,
    RestoreCollectionCommand,
)
from app.modules.collections.application.undo_collection_change import (
    UndoCollectionChange,
    UndoCollectionChangeCommand,
)
from app.modules.collections.application.update_collection import UpdateCollection
from app.modules.collections.domain.collection import Collection, CollectionKind
from app.modules.collections.domain.errors import (
    CollectionKindError,
    CollectionNotFoundError,
    HistoryEntryNotFoundError,
    InvalidCollectionError,
    NotUndoableError,
)
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ConflictError, ValidationError

router = APIRouter(
    prefix="/collections", tags=["Collections"], route_class=PermissionAwareRoute
)

_NOT_FOUND = error_response(
    CollectionNotFoundError,
    detail="Collection 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
)
_SMART = error_response(
    CollectionKindError,
    detail="Items cannot be added to or removed from a smart collection.",
)


_DELETED_HEADERS: dict[int | str, dict[str, Any]] = {
    200: {
        "headers": {
            "Link": {
                "description": LINK_DESCRIPTION,
                "schema": {"type": "string"},
            },
            "Total-Count": {
                "description": "Deleted collections in total. Always exact.",
                "schema": {"type": "integer"},
            },
        },
        "links": {
            "RestoreCollection": {
                "operationId": "restore_collection",
                "parameters": {"collection_id": "$response.body#/0/id"},
                "description": "Restore the most recently deleted one in this list.",
            },
            "PurgeCollection": {
                "operationId": "purge_collection",
                "parameters": {"collection_id": "$response.body#/0/id"},
                "description": "Permanently delete the most recently deleted one.",
            },
        },
    }
}


def _is_smart(collection: Collection) -> bool:
    return collection.kind is not CollectionKind.MANUAL


def _etag_extra(summary: CollectionSummary) -> str:
    """The state the body shows that does not move `updated_at`.

    A manual collection shows its count and whether it is the viewer's favourite. A
    smart one also shows whether the count is capped and its warnings, which change
    as items and fields do.
    """
    favourite = int(summary.collection.favourite)
    if not _is_smart(summary.collection):
        return f"{summary.item_count}:{favourite}"
    warnings = sorted([w.path, w.message] for w in summary.warnings)
    digest = hashlib.sha256(json.dumps(warnings).encode()).hexdigest()[:16]
    return f"{summary.item_count}:{int(summary.item_count_capped)}:{digest}:{favourite}"


@router.post(
    "",
    response_model=CollectionResponse,
    status_code=201,
    operation_id="create_collection",
    responses={
        **error_response(
            ConflictError, detail="Collection with slug 'watchlist' already exists"
        ),
        **error_response(
            InvalidCollectionError,
            detail="A collection name must be 1 to 120 characters.",
        ),
    },
)
async def create_collection(
    payload: CreateCollectionRequest,
    use_case: Annotated[CreateCollection, Depends(get_create_collection_use_case)],
    get_usecase: Annotated[GetCollection, Depends(get_get_collection_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> CollectionResponse:
    """Create a collection. The slug is derived from the name unless given.

    A `definition` makes it a smart collection, whose items are those matching it.
    """
    collection = await use_case.handle(payload.to_command(), actor)
    if not _is_smart(collection):
        return CollectionResponse.from_domain(
            CollectionSummary(collection=collection, item_count=0)
        )
    summary = await get_usecase.handle(
        GetCollectionQuery(collection_id=collection.id), actor
    )
    return CollectionResponse.from_domain(summary)


@router.get(
    "",
    response_model=list[CollectionListEntry],
    operation_id="list_collections",
    responses={**paging_responses("Collections")},
)
async def list_collections(
    use_case: Annotated[ListCollections, Depends(get_list_collections_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    request: Request,
    response: Response,
    page: Annotated[SearchPageParams[CollectionSort], Query()],
    item_id: Annotated[
        uuid.UUID | None,
        Query(
            description=(
                "Keep the collections this item is in: manual ones holding it and "
                + "smart ones whose definition matches it. Each smart collection is "
                + "checked, so pass `kind=manual` where smart ones are not wanted."
            )
        ),
    ] = None,
    kind: Annotated[
        CollectionKind | None,
        Query(
            description=(
                "Keep one kind only. `manual` never loads or counts smart "
                + "collections, so use it where they cannot be used."
            )
        ),
    ] = None,
    favourite: Annotated[
        bool | None,
        Query(description="Keep only your favourites, or only the rest."),
    ] = None,
    counts: Annotated[
        bool,
        Query(
            description=(
                "Count each collection's items. `false` leaves `item_count` null and "
                + "skips running every smart collection's search, for a caller that "
                + "needs only names."
            )
        ),
    ] = True,
) -> list[CollectionListEntry]:
    """List collections with item counts, optionally only those an item is in."""
    result = await use_case.handle(
        ListCollectionsQuery(
            after=page.cursor,
            limit=page.limit,
            sort=page.first_sort,
            order=page.first_order,
            then_by=page.then_by,
            item_id=item_id,
            q=page.q,
            kind=kind,
            favourite=favourite,
            counts=counts,
        ),
        actor,
    )
    set_page_headers(request, response, result)
    return [CollectionListEntry.from_domain(s) for s in result.items]


@router.get(
    "/deleted",
    response_model=list[DeletedCollectionResponse],
    operation_id="list_deleted_collections",
    responses=_DELETED_HEADERS,
)
async def list_deleted_collections(
    use_case: Annotated[
        ListDeletedCollections, Depends(get_list_deleted_collections_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
    request: Request,
    response: Response,
    page: Annotated[NewestFirstSearchPageParams[DeletedCollectionSort], Query()],
) -> list[DeletedCollectionResponse]:
    """List your deleted collections, newest deleted first unless told.

    A collection that has since been restored or purged does not stop the next page:
    the `Link` header's cursor holds the position, not the row.
    """
    result = await use_case.handle(
        ListDeletedCollectionsQuery(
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
    return [DeletedCollectionResponse.from_domain(c) for c in result.items]


@router.get(
    "/{collection_id}",
    response_model=CollectionResponse,
    operation_id="get_collection",
    responses={**conditional_get_responses(), **_NOT_FOUND},
)
async def get_collection(
    collection_id: CollectionIdPath,
    use_case: Annotated[GetCollection, Depends(get_get_collection_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    cond: ConditionalGetDep,
) -> CollectionResponse | Response:
    """Fetch a single collection by id or slug, with a smart collection's warnings."""
    summary = await use_case.handle(
        GetCollectionQuery(collection_id=collection_id), actor
    )
    # A smart collection's count moves without `updated_at`, so dates cannot 304.
    if earlier := cond.check_get(
        summary.collection,
        _etag_extra(summary),
        honour_if_modified_since=not _is_smart(summary.collection),
    ):
        return earlier
    return CollectionResponse.from_domain(summary)


@router.post(
    "/{collection_id}/history/{history_entry_id}/undo",
    response_model=CollectionUndoResponse,
    operation_id="undo_collection_change",
    responses={
        **error_response(HistoryEntryNotFoundError, detail="History entry not found"),
        **error_response(
            NotUndoableError,
            detail="Only a change to a collection's own details or items can be undone",
        ),
        **_NOT_FOUND,
    },
)
async def undo_collection_change(
    collection_id: CollectionIdPath,
    history_entry_id: Annotated[uuid.UUID, Path(description="The history entry's id.")],
    use_case: Annotated[
        UndoCollectionChange, Depends(get_undo_collection_change_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
    body: Annotated[CollectionUndoRequest, Body()] = CollectionUndoRequest(),
) -> CollectionUndoResponse:
    """Put back what an earlier change to this collection changed, where it stands.

    The undo is a new change that names the one it undoes. A field that has changed
    again since is left alone and listed under `skipped`.
    """
    outcome = await use_case.handle(
        UndoCollectionChangeCommand(
            collection_id=collection_id,
            entry_id=history_entry_id,
            fields=None if body.fields is None else tuple(body.fields),
        ),
        actor,
    )
    return CollectionUndoResponse.from_domain(outcome)


@router.get(
    "/{collection_id}/history",
    response_model=list[CollectionHistoryEntryResponse],
    operation_id="list_collection_history",
    responses={**paging_responses("Changes"), **_NOT_FOUND},
)
async def list_collection_history(
    collection_id: CollectionIdPath,
    use_case: Annotated[
        ListCollectionHistory, Depends(get_list_collection_history_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
    request: Request,
    response: Response,
    page: Annotated[NewestFirstPageParams[CollectionHistorySort], Query()],
) -> list[CollectionHistoryEntryResponse]:
    """List the changes made to a collection, newest first."""
    result = await use_case.handle(
        ListCollectionHistoryQuery(
            collection_id=collection_id,
            after=page.cursor,
            limit=page.limit,
            sort=page.first_sort,
            order=page.first_order,
        ),
        actor,
    )
    set_page_headers(request, response, result)
    return [CollectionHistoryEntryResponse.from_domain(e) for e in result.items]


@router.get(
    "/{collection_id}/items/count",
    response_model=CollectionCountResponse,
    operation_id="count_collection_items",
    responses=_NOT_FOUND,
)
async def count_collection_items(
    collection_id: CollectionIdPath,
    use_case: Annotated[
        CountCollectionItems, Depends(get_count_collection_items_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> CollectionCountResponse:
    """Count a collection's items exactly, with no cap.

    A smart collection's `item_count` stops at 1000; this does not.
    """
    count = await use_case.handle(
        CountCollectionItemsQuery(collection_id=collection_id), actor
    )
    return CollectionCountResponse(count=count)


@router.patch(
    "/{collection_id}",
    response_model=CollectionResponse,
    operation_id="update_collection",
    responses={
        **conditional_patch_responses(),
        **_NOT_FOUND,
        **error_response(
            InvalidCollectionError,
            detail="A collection name must be 1 to 120 characters.",
        ),
        **error_response(
            CollectionKindError,
            detail="Only a smart collection has a definition.",
        ),
        **error_response(
            InvalidCollectionError,
            detail="Give either a summary or reset_summary.",
        ),
    },
)
async def update_collection(
    collection_id: CollectionIdPath,
    payload: UpdateCollectionRequest,
    get_usecase: Annotated[GetCollection, Depends(get_get_collection_use_case)],
    update_usecase: Annotated[
        UpdateCollection, Depends(get_update_collection_use_case)
    ],
    cond: ConditionalPatchDep,
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> CollectionResponse | Response:
    """Update a collection's name, description, slug, smart definition or totals.

    Give `slug` to set the link or `regenerate_slug` to rebuild it from the
    name, not both. A slug in use is a 409. The old slug stops working; the id
    always does. The kind is immutable.

    `summary` sets the totals shown on the collection (up to 10 measures as for
    `POST /nodes/aggregate`; an empty list shows none) and `reset_summary` goes
    back to the automatic ones, not both. A malformed total is a 400; whether a
    total still names a field a function can read is checked when it runs.
    """
    current = await get_usecase.handle(
        GetCollectionQuery(collection_id=collection_id), actor
    )
    if earlier := cond.check_patch(current.collection, _etag_extra(current)):
        return earlier
    collection = await update_usecase.handle(payload.to_command(collection_id), actor)
    if _is_smart(collection):
        # The definition may have changed, and with it the count and warnings.
        summary = await get_usecase.handle(
            GetCollectionQuery(collection_id=collection_id), actor
        )
    else:
        summary = CollectionSummary(
            collection=collection, item_count=current.item_count
        )
    cond.set_response_etag(summary.collection, _etag_extra(summary))
    return CollectionResponse.from_domain(summary)


@router.delete(
    "/{collection_id}",
    status_code=204,
    operation_id="delete_collection",
    responses=_NOT_FOUND,
)
async def delete_collection(
    collection_id: CollectionIdPath,
    use_case: Annotated[DeleteCollection, Depends(get_delete_collection_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Soft-delete a collection. Its items are untouched."""
    await use_case.handle(DeleteCollectionCommand(collection_id=collection_id), actor)


@router.put(
    "/{collection_id}/items",
    response_model=AddItemsResponse,
    operation_id="add_items_to_collection",
    responses={
        **_NOT_FOUND,
        **_SMART,
        **error_response(
            ValidationError, detail="Unknown or deleted items: 01978c3e-2b8b-7c3a"
        ),
    },
)
async def add_items_to_collection(
    collection_id: CollectionIdPath,
    payload: AddItemsRequest,
    use_case: Annotated[
        AddItemsToCollection, Depends(get_add_items_to_collection_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> AddItemsResponse:
    """Put items on a collection. Items already on it are skipped."""
    added = await use_case.handle(
        AddItemsToCollectionCommand(
            collection_id=collection_id, item_ids=payload.item_ids
        ),
        actor,
    )
    return AddItemsResponse(added=added)


@router.post(
    "/{collection_id}/items/remove",
    status_code=204,
    operation_id="remove_items_from_collection",
    responses={**_NOT_FOUND, **_SMART},
)
async def remove_items_from_collection(
    collection_id: CollectionIdPath,
    payload: RemoveItemsRequest,
    use_case: Annotated[
        RemoveItemsFromCollection, Depends(get_remove_items_from_collection_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Take several items off a collection at once. Absent items are skipped."""
    await use_case.handle(
        RemoveItemsFromCollectionCommand(
            collection_id=collection_id, item_ids=payload.item_ids
        ),
        actor,
    )


@router.delete(
    "/{collection_id}/items/{item_id}",
    status_code=204,
    operation_id="remove_item_from_collection",
    responses={**_NOT_FOUND, **_SMART},
)
async def remove_item_from_collection(
    collection_id: CollectionIdPath,
    item_id: NodeId,
    use_case: Annotated[
        RemoveItemFromCollection, Depends(get_remove_item_from_collection_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Take an item off a collection. Removing an absent item is a no-op."""
    await use_case.handle(
        RemoveItemFromCollectionCommand(collection_id=collection_id, item_id=item_id),
        actor,
    )


@router.post(
    "/{collection_id}/restore",
    response_model=CollectionResponse,
    operation_id="restore_collection",
    responses={
        **_NOT_FOUND,
        **error_response(
            ConflictError,
            detail=(
                "A collection with slug 'weekend-watchlist' already exists. "
                + "Rename or delete it, then try again."
            ),
        ),
    },
)
async def restore_collection(
    collection_id: Annotated[
        uuid.UUID, Path(description="The deleted collection's id.")
    ],
    use_case: Annotated[RestoreCollection, Depends(get_restore_collection_use_case)],
    get_usecase: Annotated[GetCollection, Depends(get_get_collection_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> CollectionResponse:
    """Bring a deleted collection back, with the items on it.

    A smart collection comes back with its saved search. If a collection you
    have since made or renamed uses its slug, this is a 409: rename or delete
    that one first. Takes the collection's id only; a deleted collection's slug
    does not resolve.
    """
    await use_case.handle(RestoreCollectionCommand(collection_id=collection_id), actor)
    summary = await get_usecase.handle(
        GetCollectionQuery(collection_id=collection_id), actor
    )
    return CollectionResponse.from_domain(summary)


@router.delete(
    "/{collection_id}/purge",
    status_code=204,
    operation_id="purge_collection",
    responses=_NOT_FOUND,
)
async def purge_collection(
    collection_id: Annotated[
        uuid.UUID, Path(description="The deleted collection's id.")
    ],
    use_case: Annotated[
        PurgeDeletedCollection, Depends(get_purge_deleted_collection_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Permanently delete a collection that is in your deleted collections.

    This cannot be undone. Its items stay. A collection that is not deleted is
    a 404. Needs a signed-in session: a personal access token cannot purge.
    """
    await use_case.handle(
        PurgeDeletedCollectionCommand(collection_id=collection_id), actor
    )
