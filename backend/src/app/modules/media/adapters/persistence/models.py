import uuid

from sqlalchemy import ForeignKey, Index, Integer, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.database import Base
from app.platform.orm_mixins import IdentifiableMixin, OwnedMixin, TimestampedMixin


class MediaAssetModel(IdentifiableMixin, OwnedMixin, TimestampedMixin, Base):
    """ORM row for a media asset - the storage shape, kept separate from the domain."""

    __tablename__ = "media_assets"
    __table_args__ = (Index("ix_media_assets_owner_id_id", "owner_id", "id"),)

    filename: Mapped[str]
    content_type: Mapped[str]
    size: Mapped[int]
    sha256: Mapped[str]
    status: Mapped[str] = mapped_column(index=True)
    has_thumbnail: Mapped[bool] = mapped_column(default=False)
    thumbnail_sha256: Mapped[str | None] = mapped_column(default=None)
    # Where a kept source picture came from; none for a person's own upload.
    source_provider: Mapped[str | None] = mapped_column(default=None)
    source_ref: Mapped[str | None] = mapped_column(default=None)
    thumbnail_width: Mapped[int | None] = mapped_column(default=None)
    thumbnail_height: Mapped[int | None] = mapped_column(default=None)
    # The longest sides of the larger thumbnails kept, smallest first.
    thumbnail_sizes: Mapped[list[int]] = mapped_column(
        ARRAY(Integer), default=list, server_default="{}"
    )
    # Where the stored file says it was taken; none for a file that says nowhere.
    position_lat: Mapped[float | None] = mapped_column(default=None)
    position_lon: Mapped[float | None] = mapped_column(default=None)


class MediaAttachmentModel(IdentifiableMixin, TimestampedMixin, Base):
    """Polymorphic junction table linking a media asset to a target entity."""

    __tablename__ = "media_attachments"
    __table_args__ = (
        UniqueConstraint(
            "asset_id",
            "target_type",
            "target_id",
            "attribute_key",
            name="uq_media_attachment",
        ),
        Index(
            "uq_media_attachment_cover",
            "target_type",
            "target_id",
            unique=True,
            postgresql_where=text("attribute_key = 'cover'"),
        ),
    )

    asset_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_assets.id", ondelete="CASCADE"), index=True
    )
    target_type: Mapped[str] = mapped_column(index=True)
    target_id: Mapped[uuid.UUID] = mapped_column(index=True)
    attribute_key: Mapped[str | None]
    # The media field (set) the file belongs to; none is the item's default set.
    field_key: Mapped[str | None] = mapped_column(default=None)
