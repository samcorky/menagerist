import uuid
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import StreamingResponse
from starlette.requests import Request
from starlette.responses import Response

from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.http.conditional_request import (
    ConditionalGetDep,
    ConditionalPatchDep,
)
from app.entrypoints.api.shared.http.content_sniffing import sniff_and_rechain
from app.entrypoints.api.shared.http.http_headers import (
    conditional_get_responses,
    conditional_patch_responses,
)
from app.entrypoints.api.shared.http.parameters import AssetId, EdgeId, NodeId
from app.entrypoints.api.shared.http.problem_response import error_response
from app.entrypoints.api.shared.http.rate_limit import (
    RATE_LIMITED_RESPONSE,
    RateLimitBucket,
    rate_limited,
)
from app.entrypoints.api.shared.http.upload_limit_middleware import (
    PAYLOAD_TOO_LARGE_RESPONSE,
)
from app.entrypoints.api.shared.permission_aware_route import PermissionAwareRoute
from app.modules.media.adapters.api.dependencies import (
    get_attach_media_use_case,
    get_clear_media_cover_use_case,
    get_delete_media_use_case,
    get_detach_media_use_case,
    get_get_media_use_case,
    get_list_node_media_use_case,
    get_media_location_use_case,
    get_media_storage,
    get_orphan_media_use_case,
    get_promote_media_use_case,
    get_remove_media_location_use_case,
    get_removes_photo_location,
    get_set_media_cover_use_case,
    get_set_media_set_use_case,
    get_stage_media_use_case,
    get_update_media_use_case,
    get_upload_and_attach_use_case,
)
from app.modules.media.adapters.api.media.content_caching import (
    check_content_not_modified,
    check_thumbnail_not_modified,
    content_cache_headers,
    thumbnail_cache_headers,
)
from app.modules.media.adapters.api.media.content_disposition import content_disposition
from app.modules.media.adapters.api.media.schemas import (
    AttachMediaRequest,
    CoverRequest,
    DetachMediaRequest,
    MediaAssetResponse,
    MediaAttachmentResponse,
    MediaLocationResponse,
    NodeMediaItemResponse,
    SetRequest,
    UpdateMediaRequest,
)
from app.modules.media.application.attach_media import AttachMedia
from app.modules.media.application.clear_media_cover import ClearMediaCover
from app.modules.media.application.delete_media import DeleteMedia, DeleteMediaCommand
from app.modules.media.application.detach_media import DetachMedia
from app.modules.media.application.get_media import GetMedia, GetMediaQuery
from app.modules.media.application.get_media_location import (
    GetMediaLocation,
    GetMediaLocationQuery,
)
from app.modules.media.application.list_node_media import (
    ListNodeMedia,
    ListNodeMediaQuery,
)
from app.modules.media.application.orphan_media import OrphanMedia, OrphanMediaCommand
from app.modules.media.application.promote_media import (
    PromoteMedia,
    PromoteMediaCommand,
)
from app.modules.media.application.remove_media_location import (
    RemoveMediaLocation,
    RemoveMediaLocationCommand,
)
from app.modules.media.application.set_media_cover import SetMediaCover
from app.modules.media.application.set_media_set import SetMediaSet
from app.modules.media.application.stage_media import StageMedia, StageMediaCommand
from app.modules.media.application.update_media import UpdateMedia
from app.modules.media.application.upload_and_attach_media import (
    UploadAndAttachMedia,
    UploadAndAttachMediaCommand,
)
from app.modules.media.domain.content_type_safety import is_inline_safe
from app.modules.media.domain.errors import (
    COVER_ALREADY_SET_MESSAGE,
    AttachTargetNotFoundError,
    CoverAlreadySetError,
    MediaAssetNotFoundError,
    MediaAttachmentNotFoundError,
    MediaFileTooLargeError,
    ThumbnailNotAvailableError,
    UnsupportedMediaTypeError,
)
from app.modules.media.domain.media_attachment import AttachmentKey, AttachmentTarget
from app.modules.media.ports.media_storage import MediaStoragePort
from app.platform.config.media import MediaSettings, get_media_settings
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

# A file body: OpenAPI 3.1 describes raw bytes as a binary string.
_BINARY = {"type": "string", "format": "binary", "description": "The file's bytes."}

router = APIRouter(prefix="/media", tags=["Media"], route_class=PermissionAwareRoute)
# A node's media is addressed through the node.
node_media_router = APIRouter(
    prefix="/nodes", tags=["Media"], route_class=PermissionAwareRoute
)
# So is a connection's.
edge_media_router = APIRouter(
    prefix="/edges", tags=["Media"], route_class=PermissionAwareRoute
)


async def _chunks(upload: UploadFile) -> AsyncGenerator[bytes]:
    while chunk := await upload.read(64 * 1024):
        yield chunk


# ── Stage-only upload ──────────────────────────────────────────────────────────


@router.post(
    "",
    response_model=MediaAssetResponse,
    status_code=201,
    operation_id="stage_media",
    dependencies=[Depends(rate_limited(RateLimitBucket.UPLOADS))],
    responses={
        **RATE_LIMITED_RESPONSE,
        **error_response(MediaFileTooLargeError, detail="upload exceeds the limit"),
        **PAYLOAD_TOO_LARGE_RESPONSE,
    },
)
async def stage_media(
    file: Annotated[UploadFile, File(description="The file to upload.")],
    use_case: Annotated[StageMedia, Depends(get_stage_media_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    settings: Annotated[MediaSettings, Depends(get_media_settings)],
    remove_location: Annotated[bool, Depends(get_removes_photo_location)],
) -> MediaAssetResponse:
    """Stage an upload, streaming it to temporary storage.

    A picture's GPS position is taken out if you have asked for that in your settings.
    """
    sniffed_content_type, stream = await sniff_and_rechain(_chunks(file))
    asset = await use_case.handle(
        StageMediaCommand(
            filename=file.filename or "upload",
            content_type=file.content_type or "application/octet-stream",
            stream=stream,
            sniffed_content_type=sniffed_content_type,
            max_size=settings.max_upload_size,
            remove_location=remove_location,
        ),
        actor,
    )
    return MediaAssetResponse.from_domain(asset, uploaded=True)


# ── Upload + attach in one shot ────────────────────────────────────────────────


@router.post(
    "/attachments",
    response_model=MediaAttachmentResponse,
    status_code=201,
    operation_id="upload_and_attach_media",
    dependencies=[Depends(rate_limited(RateLimitBucket.UPLOADS))],
    responses={
        **RATE_LIMITED_RESPONSE,
        **error_response(MediaFileTooLargeError, detail="upload exceeds the limit"),
        **PAYLOAD_TOO_LARGE_RESPONSE,
        **error_response(
            UnsupportedMediaTypeError, detail="content type not permitted"
        ),
        **error_response(
            AttachTargetNotFoundError,
            detail="node 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
        ),
        **error_response(
            CoverAlreadySetError,
            detail=COVER_ALREADY_SET_MESSAGE,
        ),
    },
)
async def upload_and_attach_media(
    file: Annotated[UploadFile, File(description="The file to upload.")],
    use_case: Annotated[UploadAndAttachMedia, Depends(get_upload_and_attach_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    settings: Annotated[MediaSettings, Depends(get_media_settings)],
    remove_location: Annotated[bool, Depends(get_removes_photo_location)],
    target_type: Annotated[AttachmentTarget, Form()],
    target_id: Annotated[
        uuid.UUID, Form(description="The id of what to attach it to.")
    ],
    attribute_key: Annotated[
        AttachmentKey | None,
        Form(description="The slot it fills, such as `cover`; none for a plain one."),
    ] = None,
    field_key: Annotated[
        str | None,
        Form(
            description="The set it belongs to: the key of one of the item type's "
            + "media fields; none for the item's default set."
        ),
    ] = None,
) -> MediaAttachmentResponse:
    """Stream a file to storage and attach it to a graph entity in one request.

    A picture's GPS position is taken out if you have asked for that in your settings.
    """
    sniffed_content_type, stream = await sniff_and_rechain(_chunks(file))
    attachment = await use_case.handle(
        UploadAndAttachMediaCommand(
            filename=file.filename or "upload",
            content_type=file.content_type or "application/octet-stream",
            stream=stream,
            sniffed_content_type=sniffed_content_type,
            target_type=target_type,
            target_id=target_id,
            attribute_key=attribute_key,
            field_key=field_key,
            max_size=settings.max_upload_size,
            remove_location=remove_location,
        ),
        actor,
    )
    return MediaAttachmentResponse.from_domain(attachment, uploaded=True)


# ── Node media listing ─────────────────────────────────────────────────────────


@node_media_router.get(
    "/{node_id}/media",
    response_model=list[NodeMediaItemResponse],
    operation_id="list_node_media",
)
async def list_node_media(
    node_id: NodeId,
    use_case: Annotated[ListNodeMedia, Depends(get_list_node_media_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> list[NodeMediaItemResponse]:
    """List all media assets currently attached to a node, with their slot labels."""
    items = await use_case.handle(ListNodeMediaQuery(target_id=node_id), actor)
    return [NodeMediaItemResponse.from_domain(i) for i in items]


@edge_media_router.get(
    "/{edge_id}/media",
    response_model=list[NodeMediaItemResponse],
    operation_id="list_edge_media",
)
async def list_edge_media(
    edge_id: EdgeId,
    use_case: Annotated[ListNodeMedia, Depends(get_list_node_media_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> list[NodeMediaItemResponse]:
    """List all media assets currently attached to a connection."""
    items = await use_case.handle(
        ListNodeMediaQuery(target_id=edge_id, target_type=AttachmentTarget.EDGE),
        actor,
    )
    return [NodeMediaItemResponse.from_domain(i) for i in items]


# ── Per-asset metadata + content ───────────────────────────────────────────────


@router.get(
    "/{asset_id}",
    response_model=MediaAssetResponse,
    operation_id="get_media",
    responses={
        **conditional_get_responses(),
        **error_response(
            MediaAssetNotFoundError,
            detail="Media asset 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
        ),
        304: {
            "description": "Not modified: the condition matched, so there is no body."
        },
    },
)
async def get_media(
    asset_id: AssetId,
    use_case: Annotated[GetMedia, Depends(get_get_media_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    cond: ConditionalGetDep,
) -> MediaAssetResponse | Response:
    """Fetch a media asset's metadata by id."""
    asset = await use_case.handle(GetMediaQuery(asset_id=asset_id), actor)
    if earlier := cond.check_get(asset):
        return earlier
    return MediaAssetResponse.from_domain(asset)


@router.patch(
    "/{asset_id}",
    response_model=MediaAssetResponse,
    operation_id="update_media",
    responses={
        **conditional_patch_responses(),
        **error_response(
            MediaAssetNotFoundError,
            detail="Media asset 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
        ),
        **error_response(
            ValidationError, detail="filename extension cannot be changed"
        ),
    },
)
async def update_media(
    asset_id: AssetId,
    payload: UpdateMediaRequest,
    get_use_case: Annotated[GetMedia, Depends(get_get_media_use_case)],
    update_use_case: Annotated[UpdateMedia, Depends(get_update_media_use_case)],
    cond: ConditionalPatchDep,
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> MediaAssetResponse | Response:
    """Update the media asset's editable filename."""
    current = await get_use_case.handle(GetMediaQuery(asset_id=asset_id), actor)
    if earlier := cond.check_patch(current):
        return earlier
    asset = await update_use_case.handle(payload.to_command(asset_id), actor)
    cond.set_response_etag(asset)
    return MediaAssetResponse.from_domain(asset)


_NOT_FOUND = error_response(
    MediaAssetNotFoundError,
    detail="Media asset 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
)


@router.get(
    "/{asset_id}/location",
    response_model=MediaLocationResponse,
    operation_id="get_media_location",
    responses={**_NOT_FOUND},
)
async def get_media_location(
    asset_id: AssetId,
    response: Response,
    use_case: Annotated[GetMediaLocation, Depends(get_media_location_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> MediaLocationResponse:
    """Say where a picture records it was taken, read from the file each time."""
    point = await use_case.handle(GetMediaLocationQuery(asset_id=asset_id), actor)
    response.headers["Cache-Control"] = "private, no-store"
    return MediaLocationResponse.from_point(point)


@router.delete(
    "/{asset_id}/location",
    status_code=204,
    operation_id="remove_media_location",
    responses={**_NOT_FOUND},
)
async def remove_media_location(
    asset_id: AssetId,
    use_case: Annotated[
        RemoveMediaLocation, Depends(get_remove_media_location_use_case)
    ],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Take the GPS position out of a stored picture. It cannot be undone.

    The picture itself is not re-encoded. Succeeds if there was nothing to remove.
    """
    await use_case.handle(RemoveMediaLocationCommand(asset_id=asset_id), actor)


@router.get(
    "/{asset_id}/content",
    operation_id="stream_media_content",
    response_class=Response,
    response_model=None,
    responses={
        200: {"content": {"application/octet-stream": {"schema": _BINARY}}},
        **error_response(
            MediaAssetNotFoundError,
            detail="Media asset 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
        ),
    },
)
async def stream_media_content(
    asset_id: AssetId,
    request: Request,
    get_use_case: Annotated[GetMedia, Depends(get_get_media_use_case)],
    storage: Annotated[MediaStoragePort, Depends(get_media_storage)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> StreamingResponse | Response:
    """Stream the binary content of a media asset.

    ``Content-Disposition: inline`` lets browsers render images and PDFs
    directly; unsafe types (e.g. HTML, SVG) are forced to ``attachment``.
    For an explicit download, point an ``<a download>`` tag at this URL -
    the ``download`` attribute overrides the inline disposition client-side
    without needing a separate endpoint.
    """
    asset = await get_use_case.handle(GetMediaQuery(asset_id=asset_id), actor)
    if not_modified := check_content_not_modified(request, asset):
        return not_modified
    disposition_type = "inline" if is_inline_safe(asset.content_type) else "attachment"
    return StreamingResponse(
        storage.retrieve(asset.id, asset.status),
        media_type=asset.content_type,
        headers={
            "Content-Disposition": content_disposition(
                disposition_type, asset.filename
            ),
            "Content-Length": str(asset.size),
            **content_cache_headers(asset),
        },
    )


@router.get(
    "/{asset_id}/thumbnail",
    operation_id="stream_media_thumbnail",
    response_class=Response,
    dependencies=[Depends(rate_limited(RateLimitBucket.THUMBNAILS))],
    response_model=None,
    responses={
        **RATE_LIMITED_RESPONSE,
        200: {"content": {"image/webp": {"schema": _BINARY}}},
        **error_response(
            MediaAssetNotFoundError,
            detail="Media asset 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
        ),
        **error_response(
            ThumbnailNotAvailableError,
            detail="No thumbnail available for this asset",
        ),
    },
)
async def stream_media_thumbnail(
    asset_id: AssetId,
    request: Request,
    get_use_case: Annotated[GetMedia, Depends(get_get_media_use_case)],
    storage: Annotated[MediaStoragePort, Depends(get_media_storage)],
    actor: Annotated[Actor, Depends(get_current_actor)],
    size: Annotated[
        int | None,
        Query(
            description="Which thumbnail: the longest side of one of the larger ones "
            + "listed in the asset's `thumbnail_sizes`. Without it, the small one "
            + "every picture has."
        ),
    ] = None,
) -> StreamingResponse | Response:
    """Stream the WEBP thumbnail for a media asset.

    Returns 404 via ``ThumbnailNotAvailableError`` if the asset was not
    eligible for thumbnail generation (e.g. non-image, SVG, or oversized), or has
    no thumbnail of the `size` asked for.
    """
    asset = await get_use_case.handle(GetMediaQuery(asset_id=asset_id), actor)
    if not asset.has_thumbnail or (
        size is not None and size not in asset.thumbnail_sizes
    ):
        raise ThumbnailNotAvailableError(f"No thumbnail available for asset {asset_id}")
    if not_modified := check_thumbnail_not_modified(request, asset, size):
        return not_modified
    return StreamingResponse(
        storage.retrieve_thumbnail(asset.id, asset.status, size=size),
        media_type="image/webp",
        headers={
            "Content-Disposition": content_disposition(
                "inline", f"{asset.filename}.webp"
            ),
            **thumbnail_cache_headers(asset, size),
        },
    )


# ── Attachment management ──────────────────────────────────────────────────────


@router.post(
    "/{asset_id}/attachments",
    response_model=MediaAttachmentResponse,
    status_code=201,
    operation_id="attach_media",
    responses={
        **error_response(
            MediaAssetNotFoundError,
            detail="Media asset 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
        ),
        **error_response(
            UnsupportedMediaTypeError, detail="content type not permitted"
        ),
        **error_response(
            CoverAlreadySetError,
            detail=COVER_ALREADY_SET_MESSAGE,
        ),
    },
)
async def attach_media(
    asset_id: AssetId,
    payload: AttachMediaRequest,
    use_case: Annotated[AttachMedia, Depends(get_attach_media_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> MediaAttachmentResponse:
    """Attach an already-staged asset to a graph entity."""
    attachment = await use_case.handle(payload.to_command(asset_id), actor)
    return MediaAttachmentResponse.from_domain(attachment)


@router.delete(
    "/{asset_id}/attachments",
    status_code=204,
    operation_id="detach_media",
    responses={
        **error_response(
            MediaAttachmentNotFoundError,
            detail="No attachment found for the given asset + target",
        ),
    },
)
async def detach_media(
    asset_id: AssetId,
    payload: Annotated[DetachMediaRequest, Query()],
    use_case: Annotated[DetachMedia, Depends(get_detach_media_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Remove the attachment record; orphan the asset if no other attachments remain."""
    await use_case.handle(payload.to_command(asset_id), actor)


@router.post(
    "/{asset_id}/attachments/cover",
    response_model=MediaAttachmentResponse,
    operation_id="set_media_cover",
    responses={
        **error_response(
            MediaAssetNotFoundError,
            detail="Media asset 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
        ),
        **error_response(
            UnsupportedMediaTypeError,
            detail="'application/pdf' cannot be used as a cover",
        ),
        **error_response(
            MediaAttachmentNotFoundError,
            detail="No attachment found for the given asset + target",
        ),
    },
)
async def set_media_cover(
    asset_id: AssetId,
    payload: CoverRequest,
    use_case: Annotated[SetMediaCover, Depends(get_set_media_cover_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> MediaAttachmentResponse:
    """Mark the asset's attachment as cover, atomically clearing any previous cover."""
    attachment = await use_case.handle(payload.to_set_command(asset_id), actor)
    return MediaAttachmentResponse.from_domain(attachment)


@router.put(
    "/{asset_id}/attachments/set",
    response_model=MediaAttachmentResponse,
    operation_id="set_media_set",
    responses={
        **error_response(
            MediaAssetNotFoundError,
            detail="Media asset 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
        ),
        **error_response(
            MediaAttachmentNotFoundError,
            detail="No attachment found for the given asset + target",
        ),
    },
)
async def set_media_set(
    asset_id: AssetId,
    payload: SetRequest,
    use_case: Annotated[SetMediaSet, Depends(get_set_media_set_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> MediaAttachmentResponse:
    """Move the asset's attachment into a set of the item's media, or out of any."""
    attachment = await use_case.handle(payload.to_command(asset_id), actor)
    return MediaAttachmentResponse.from_domain(attachment)


@router.delete(
    "/{asset_id}/attachments/cover",
    status_code=204,
    operation_id="clear_media_cover",
    responses={
        **error_response(
            MediaAttachmentNotFoundError,
            detail="No attachment found for the given asset + target",
        ),
    },
)
async def clear_media_cover(
    asset_id: AssetId,
    payload: Annotated[CoverRequest, Query()],
    use_case: Annotated[ClearMediaCover, Depends(get_clear_media_cover_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Clear the asset's cover flag; the asset stays attached to the target."""
    await use_case.handle(payload.to_clear_command(asset_id), actor)


# ── Admin / repair tools (kept for operational use) ────────────────────────────


@router.post(
    "/{asset_id}/promote",
    response_model=MediaAssetResponse,
    operation_id="promote_media",
    responses={
        **error_response(
            MediaAssetNotFoundError,
            detail="Media asset 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
        ),
        **error_response(ValidationError, detail="cannot promote a 'attached' asset"),
    },
)
async def promote_media(
    asset_id: AssetId,
    use_case: Annotated[PromoteMedia, Depends(get_promote_media_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> MediaAssetResponse:
    """(Admin) Manually promote a staged asset without creating an attachment record."""
    asset = await use_case.handle(PromoteMediaCommand(asset_id=asset_id), actor)
    return MediaAssetResponse.from_domain(asset)


@router.post(
    "/{asset_id}/orphan",
    response_model=MediaAssetResponse,
    operation_id="orphan_media",
    responses={
        **error_response(
            MediaAssetNotFoundError,
            detail="Media asset 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
        ),
        **error_response(ValidationError, detail="cannot orphan a 'staged' asset"),
    },
)
async def orphan_media(
    asset_id: AssetId,
    use_case: Annotated[OrphanMedia, Depends(get_orphan_media_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> MediaAssetResponse:
    """(Admin) Manually orphan an attached asset."""
    asset = await use_case.handle(OrphanMediaCommand(asset_id=asset_id), actor)
    return MediaAssetResponse.from_domain(asset)


@router.delete(
    "/{asset_id}",
    status_code=204,
    operation_id="delete_media",
    responses=error_response(
        MediaAssetNotFoundError,
        detail="Media asset 01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20 not found",
    ),
)
async def delete_media(
    asset_id: AssetId,
    use_case: Annotated[DeleteMedia, Depends(get_delete_media_use_case)],
    actor: Annotated[Actor, Depends(get_current_actor)],
) -> None:
    """Hard-delete a media asset and its stored file."""
    await use_case.handle(DeleteMediaCommand(asset_id=asset_id), actor)
