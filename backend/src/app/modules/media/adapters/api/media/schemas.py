import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.media.application.attach_media import AttachMediaCommand
from app.modules.media.application.clear_media_cover import ClearMediaCoverCommand
from app.modules.media.application.detach_media import DetachMediaCommand
from app.modules.media.application.fetch_and_attach_media import (
    FetchAndAttachMediaCommand,
)
from app.modules.media.application.set_media_cover import SetMediaCoverCommand
from app.modules.media.application.set_media_set import SetMediaSetCommand
from app.modules.media.application.update_media import UpdateMediaCommand
from app.modules.media.domain.media_asset import MediaStatus
from app.modules.media.domain.media_attachment import AttachmentKey, AttachmentTarget
from app.platform.request_model import RequestModel

if TYPE_CHECKING:
    from app.modules.media.application.list_node_media import NodeMediaItem
    from app.modules.media.domain.media_asset import MediaAsset
    from app.modules.media.domain.media_attachment import MediaAttachment

_ATTACHMENT_EXAMPLE: dict[str, Any] = {
    "target_type": "node",
    "target_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
    "attribute_key": "cover",
}


class AttachMediaRequest(RequestModel):
    """Request body for attaching an already-staged asset to a graph entity."""

    model_config = ConfigDict(json_schema_extra={"examples": [_ATTACHMENT_EXAMPLE]})

    target_type: AttachmentTarget
    target_id: uuid.UUID = Field(description="The id of what to attach it to.")
    attribute_key: AttachmentKey | None = Field(
        default=None,
        description="The slot it fills, such as `cover`; none for a plain attachment.",
    )
    field_key: str | None = Field(
        default=None,
        description="The set it belongs to: the key of one of the item type's media "
        + "fields; none for the item's default set.",
    )

    def to_command(self, asset_id: uuid.UUID) -> AttachMediaCommand:
        """Convert this request into an `AttachMediaCommand` for `asset_id`."""
        return AttachMediaCommand(
            asset_id=asset_id,
            target_type=self.target_type,
            target_id=self.target_id,
            attribute_key=self.attribute_key,
            field_key=self.field_key,
        )


class FetchAndAttachMediaRequest(RequestModel):
    """Keep a copy of the file an item's link field points to, as one of its files."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "target_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20",
                    "field": "datasheet",
                }
            ]
        }
    )

    target_id: uuid.UUID = Field(description="The item whose link it is.")
    field: str = Field(
        min_length=1,
        max_length=200,
        description="The key of one of the item's link fields. The address is read "
        + "from the item, never sent.",
    )

    def to_command(self, max_size: int) -> FetchAndAttachMediaCommand:
        """Convert this request into a command, kept within `max_size` bytes."""
        return FetchAndAttachMediaCommand(
            target_id=self.target_id, field=self.field, max_size=max_size
        )


class DetachMediaRequest(RequestModel):
    """Query parameters identifying the attachment to remove for a given asset."""

    model_config = ConfigDict(json_schema_extra={"examples": [_ATTACHMENT_EXAMPLE]})

    target_type: AttachmentTarget = Field(description="What the asset is attached to.")
    target_id: uuid.UUID = Field(description="The id of what it is attached to.")
    attribute_key: AttachmentKey | None = Field(
        default=None,
        description="The slot it fills, such as `cover`; none for a plain attachment.",
    )

    def to_command(self, asset_id: uuid.UUID) -> DetachMediaCommand:
        """Convert this request into a `DetachMediaCommand` for `asset_id`."""
        return DetachMediaCommand(
            asset_id=asset_id,
            target_type=self.target_type,
            target_id=self.target_id,
            attribute_key=self.attribute_key,
        )


class CoverRequest(RequestModel):
    """The target whose cover to set (a body) or clear (query parameters)."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "target_type": "node",
                    "target_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
                }
            ]
        }
    )

    target_type: AttachmentTarget = Field(description="What the asset is attached to.")
    target_id: uuid.UUID = Field(description="The id of what it is attached to.")

    def to_set_command(self, asset_id: uuid.UUID) -> SetMediaCoverCommand:
        """Convert this request into a `SetMediaCoverCommand` for `asset_id`."""
        return SetMediaCoverCommand(
            asset_id=asset_id,
            target_type=self.target_type,
            target_id=self.target_id,
        )

    def to_clear_command(self, asset_id: uuid.UUID) -> ClearMediaCoverCommand:
        """Convert this request into a `ClearMediaCoverCommand` for `asset_id`."""
        return ClearMediaCoverCommand(
            asset_id=asset_id,
            target_type=self.target_type,
            target_id=self.target_id,
        )


class SetRequest(RequestModel):
    """Which set of an item's media to move a file into."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "target_type": "node",
                    "target_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
                    "field_key": "receipts",
                }
            ]
        }
    )

    target_type: AttachmentTarget = Field(description="What the asset is attached to.")
    target_id: uuid.UUID = Field(description="The id of what it is attached to.")
    field_key: str | None = Field(
        description="The key of the media field whose set it moves into; null for the "
        + "item's default set."
    )

    def to_command(self, asset_id: uuid.UUID) -> SetMediaSetCommand:
        """Convert this request into a `SetMediaSetCommand` for `asset_id`."""
        return SetMediaSetCommand(
            asset_id=asset_id,
            target_type=self.target_type,
            target_id=self.target_id,
            field_key=self.field_key,
        )


class UpdateMediaRequest(RequestModel):
    """Request body for updating a media asset."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"filename": "front page"}]}
    )

    filename: str = Field(description="The new file name.")

    def to_command(self, asset_id: uuid.UUID) -> UpdateMediaCommand:
        """Convert this request into an `UpdateMediaCommand` for `asset_id`."""
        return UpdateMediaCommand(asset_id=asset_id, filename=self.filename)


_THUMB = "/api/v1/media/01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20/thumbnail"
_EXAMPLE: dict[str, Any] = {
    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20",
    "filename": "cover.jpg",
    "content_type": "image/jpeg",
    "size": 2_048_00,
    "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "status": "attached",
    "content_url": "/api/v1/media/01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20/content",
    "thumbnail_url": "/api/v1/media/01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20/thumbnail",
    "thumbnail_width": 320,
    "thumbnail_height": 240,
    "thumbnail_sizes": [
        {
            "width": 640,
            "height": 480,
            "url": _THUMB + "?size=640",
        }
    ],
    "source_provider": "tmdb",
    "source_ref": "pXo5T1zUjwFSBVlbJGV9ZmFMYmZ.jpg",
    "created_at": "2026-09-07T10:00:00Z",
    "updated_at": "2026-09-07T10:00:00Z",
}


class PhotoPoint(BaseModel):
    """A position in decimal degrees (WGS 84)."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"lat": 51.5074, "lon": -0.1278}]}
    )

    lat: float = Field(description="Latitude.")
    lon: float = Field(description="Longitude.")


class MediaLocationResponse(BaseModel):
    """Where a picture records it was taken."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"location": {"lat": 51.5074, "lon": -0.1278}}]}
    )

    location: PhotoPoint | None = Field(
        description="Null when the file records no position."
    )

    @classmethod
    def from_point(cls, point: tuple[float, float] | None) -> MediaLocationResponse:
        """Build a response from a (latitude, longitude) pair."""
        return cls(location=PhotoPoint(lat=point[0], lon=point[1]) if point else None)


class ThumbnailSizeResponse(BaseModel):
    """One of the larger thumbnails kept beside a photo's small one."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "width": 640,
                    "height": 480,
                    "url": _THUMB + "?size=640",
                }
            ]
        }
    )

    width: int = Field(description="Its width in pixels, upright.")
    height: int = Field(description="Its height in pixels, upright.")
    url: str = Field(description="Where to fetch it.")


def _thumbnail_sizes(asset: MediaAsset) -> list[ThumbnailSizeResponse]:
    """The larger thumbnails, each with the shape the small one has.

    A thumbnail is scaled until its longest side is `size`, so its other side follows
    from the small thumbnail's shape, to the pixel.
    """
    width, height = asset.thumbnail_width, asset.thumbnail_height
    if not width or not height:
        return []
    longest = max(width, height)
    return [
        ThumbnailSizeResponse(
            width=round(width * size / longest),
            height=round(height * size / longest),
            url=f"/api/v1/media/{asset.id}/thumbnail?size={size}",
        )
        for size in asset.thumbnail_sizes
    ]


class MediaAssetResponse(BaseModel):
    """A media asset as returned by the API."""

    model_config = ConfigDict(json_schema_extra={"examples": [_EXAMPLE]})

    id: uuid.UUID = Field(description="The asset's id.")
    filename: str = Field(description="Its file name.")
    content_type: str = Field(description="Its media type, such as `image/jpeg`.")
    size: int = Field(description="Its size in bytes.")
    sha256: str = Field(description="The SHA-256 of its bytes, in hex.")
    status: MediaStatus
    content_url: str = Field(description="Where to download the file.")
    thumbnail_url: str | None = Field(
        description="Where to fetch a WebP thumbnail; null if there is none."
    )
    thumbnail_width: int | None = Field(
        description="The thumbnail's width in pixels, upright; null if not known."
    )
    thumbnail_height: int | None = Field(
        description="The thumbnail's height in pixels, upright; null if not known."
    )
    thumbnail_sizes: list[ThumbnailSizeResponse] = Field(
        description="Larger thumbnails of the same picture, smallest first, for a "
        + "screen to choose between (`srcset`). Empty for a small picture, and for "
        + "one whose thumbnails have not been regenerated since these were added."
    )
    source_provider: str | None = Field(
        description="The key of the source it was kept from, such as `tmdb`; null for "
        + "a file a person uploaded."
    )
    source_ref: str | None = Field(
        description="The source's reference to the picture it was kept from; null for "
        + "a file a person uploaded."
    )
    created_at: datetime = Field(description="When it was uploaded.")
    updated_at: datetime = Field(description="When it last changed.")
    taken_at: PhotoPoint | None = Field(
        default=None,
        description="Where the file says the picture was taken; null if it says "
        + "nowhere, or if the position was taken out of it. In the reply to an upload "
        + "it is where the picture said it was taken, even if that was then taken "
        + "out, to offer for the item.",
    )

    @classmethod
    def from_domain(
        cls, asset: MediaAsset, *, uploaded: bool = False
    ) -> MediaAssetResponse:
        """Build a response from a domain `MediaAsset`."""
        point = (asset.taken_at or asset.position) if uploaded else asset.position
        return cls(
            taken_at=PhotoPoint(lat=point[0], lon=point[1]) if point else None,
            id=asset.id,
            filename=asset.filename,
            content_type=asset.content_type,
            size=asset.size,
            sha256=asset.sha256,
            status=asset.status,
            content_url=f"/api/v1/media/{asset.id}/content",
            thumbnail_url=(
                f"/api/v1/media/{asset.id}/thumbnail" if asset.has_thumbnail else None
            ),
            thumbnail_width=asset.thumbnail_width,
            thumbnail_height=asset.thumbnail_height,
            thumbnail_sizes=_thumbnail_sizes(asset),
            source_provider=asset.source_provider,
            source_ref=asset.source_ref,
            created_at=asset.created_at,
            updated_at=asset.updated_at,
        )


class NodeMediaItemResponse(BaseModel):
    """A media asset with its attachment slot label, as returned by list_node_media."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {**_EXAMPLE, "attribute_key": "cover", "field_key": "box-photos"}
            ],
        }
    )

    id: uuid.UUID = Field(description="The asset's id.")
    filename: str = Field(description="Its file name.")
    content_type: str = Field(description="Its media type, such as `image/jpeg`.")
    size: int = Field(description="Its size in bytes.")
    sha256: str = Field(description="The SHA-256 of its bytes, in hex.")
    status: MediaStatus
    content_url: str = Field(description="Where to download the file.")
    thumbnail_url: str | None = Field(
        description="Where to fetch a WebP thumbnail; null if there is none."
    )
    thumbnail_width: int | None = Field(
        description="The thumbnail's width in pixels, upright; null if not known."
    )
    thumbnail_height: int | None = Field(
        description="The thumbnail's height in pixels, upright; null if not known."
    )
    thumbnail_sizes: list[ThumbnailSizeResponse] = Field(
        description="Larger thumbnails of the same picture, smallest first, for a "
        + "screen to choose between (`srcset`). Empty for a small picture, and for "
        + "one whose thumbnails have not been regenerated since these were added."
    )
    source_provider: str | None = Field(
        description="The key of the source it was kept from, such as `tmdb`; null for "
        + "a file a person uploaded."
    )
    source_ref: str | None = Field(
        description="The source's reference to the picture it was kept from; null for "
        + "a file a person uploaded."
    )
    created_at: datetime = Field(description="When it was uploaded.")
    updated_at: datetime = Field(description="When it last changed.")
    taken_at: PhotoPoint | None = Field(
        default=None,
        description="Where the file says the picture was taken; null if it says "
        + "nowhere, or if the position was taken out of it.",
    )
    attribute_key: AttachmentKey | None = Field(
        description="The slot it fills on the item, such as `cover`; null if none."
    )
    field_key: str | None = Field(
        description="The set it is in: the key of one of the item type's media "
        + "fields; null for the item's default set."
    )

    @classmethod
    def from_domain(cls, item: NodeMediaItem) -> NodeMediaItemResponse:
        """Build a response from a `NodeMediaItem`."""
        base = MediaAssetResponse.from_domain(item.asset)
        return cls(
            **base.model_dump(),
            attribute_key=item.attribute_key,
            field_key=item.field_key,
        )


class MediaAttachmentResponse(BaseModel):
    """A media attachment record as returned by the API."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e21",
                    "asset_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20",
                    "target_type": "node",
                    "target_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
                    "attribute_key": "cover",
                    "field_key": "box-photos",
                    "created_at": "2026-09-07T10:00:00Z",
                }
            ]
        }
    )

    id: uuid.UUID = Field(description="The attachment's id.")
    asset_id: uuid.UUID = Field(description="The asset attached.")
    target_type: str = Field(description="What it is attached to: `node` or `edge`.")
    target_id: uuid.UUID = Field(description="The id of what it is attached to.")
    attribute_key: AttachmentKey | None = Field(
        description="The slot it fills, such as `cover`; null for a plain attachment."
    )
    field_key: str | None = Field(
        description="The set it is in: the key of one of the item type's media "
        + "fields; null for the item's default set."
    )
    created_at: datetime = Field(description="When it was attached.")
    taken_at: PhotoPoint | None = Field(
        default=None,
        description="In the reply to an upload, where the picture says it was taken, "
        + "to offer for the item; it is not saved. Null otherwise.",
    )

    @classmethod
    def from_domain(
        cls, attachment: MediaAttachment, *, uploaded: bool = False
    ) -> MediaAttachmentResponse:
        """Build a response from a domain `MediaAttachment`."""
        point = attachment.taken_at if uploaded else None
        return cls(
            taken_at=PhotoPoint(lat=point[0], lon=point[1]) if point else None,
            id=attachment.id,
            asset_id=attachment.asset_id,
            target_type=attachment.target_type.value,
            target_id=attachment.target_id,
            attribute_key=attachment.attribute_key,
            field_key=attachment.field_key,
            created_at=attachment.created_at,
        )
