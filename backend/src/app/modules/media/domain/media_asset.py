import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from app.shared_kernel.errors import ValidationError
from app.shared_kernel.mixins import Identifiable, Owned, Timestamped


class MediaStatus(StrEnum):
    """Lifecycle state of a media asset."""

    STAGED = "staged"
    ATTACHED = "attached"
    ORPHANED = "orphaned"


@dataclass(frozen=True, kw_only=True)
class StoredOriginal:
    """Where an asset's original file is kept, and what it should hold.

    Only fields every schema version has had, so a backup taken before a
    migration can read them from a database that is not yet up to date.
    """

    asset_id: uuid.UUID
    status: MediaStatus
    size: int
    sha256: str


@dataclass(kw_only=True, eq=False)
class MediaAsset(Identifiable, Owned, Timestamped):
    """Binary media asset attached to a target entity."""

    filename: str
    content_type: str
    size: int
    sha256: str
    status: MediaStatus
    has_thumbnail: bool = False
    thumbnail_sha256: str | None = None
    # The thumbnail's size in pixels, already turned upright, so its shape is the
    # picture's. None for an asset with no thumbnail, or one made before it was kept.
    thumbnail_width: int | None = None
    thumbnail_height: int | None = None
    # The longest sides of the larger thumbnails kept beside it (`THUMBNAIL_SIZES`),
    # smallest first; only those the picture is big enough for. Empty for an asset
    # made before they existed, until its thumbnails are regenerated.
    thumbnail_sizes: tuple[int, ...] = ()
    # Where the file came from when a person kept a source's picture (the source's key
    # and its reference to the picture), so it can be credited. None for own uploads.
    source_provider: str | None = None
    source_ref: str | None = None
    # Where the stored file says it was taken, as (latitude, longitude), kept beside it
    # so pictures can be placed on a map without opening each one. The file is the
    # source of truth: None for a file with no position, and once it is removed.
    position: tuple[float, float] | None = None
    # Where the picture said it was taken while it was being uploaded, so the person can
    # be offered it even when it is then removed from the file. Never saved.
    taken_at: tuple[float, float] | None = None

    def __post_init__(self) -> None:
        """Validate invariants after construction."""
        if not self.filename.strip():
            raise ValidationError("filename must be provided")

    @classmethod
    def create(
        cls,
        *,
        asset_id: uuid.UUID | None = None,
        owner_id: uuid.UUID,
        filename: str,
        content_type: str,
        size: int,
        sha256: str,
        source_provider: str | None = None,
        source_ref: str | None = None,
    ) -> MediaAsset:
        """Create a new staged media asset."""
        now = datetime.now(UTC)
        return cls(
            id=asset_id if asset_id is not None else uuid.uuid7(),
            owner_id=owner_id,
            filename=filename,
            content_type=content_type,
            size=size,
            sha256=sha256,
            source_provider=source_provider,
            source_ref=source_ref,
            status=MediaStatus.STAGED,
            created_at=now,
            updated_at=now,
        )

    def duplicate(self, *, owner_id: uuid.UUID) -> MediaAsset:
        """Return a new, attached asset describing a copy of this one's file.

        The caller copies the stored file (and thumbnail) under the new id.
        """
        now = datetime.now(UTC)
        return MediaAsset(
            id=uuid.uuid7(),
            owner_id=owner_id,
            filename=self.filename,
            content_type=self.content_type,
            size=self.size,
            sha256=self.sha256,
            status=MediaStatus.ATTACHED,
            has_thumbnail=self.has_thumbnail,
            thumbnail_sha256=self.thumbnail_sha256,
            thumbnail_width=self.thumbnail_width,
            thumbnail_height=self.thumbnail_height,
            thumbnail_sizes=self.thumbnail_sizes,
            source_provider=self.source_provider,
            source_ref=self.source_ref,
            position=self.position,
            created_at=now,
            updated_at=now,
        )

    @staticmethod
    def _extension(name: str) -> str:
        dot = name.rfind(".")
        return name[dot:].lower() if dot != -1 else ""

    def rename(self, filename: str) -> None:
        """Rename the media asset while preserving its original extension."""
        with self.changing():
            normalised = filename.strip()
            if not normalised:
                raise ValidationError("filename must be provided")

            original_extension = self._extension(self.filename)
            requested_extension = self._extension(normalised)

            if (
                original_extension
                and requested_extension
                and requested_extension != original_extension
            ):
                raise ValidationError("filename extension cannot be changed")

            if requested_extension:
                final_filename = normalised
            else:
                final_filename = f"{normalised}{original_extension}"

            self.filename = final_filename

    def replace_content(self, *, size: int, sha256: str) -> None:
        """Record that the stored file was rewritten, as to remove its location."""
        with self.changing():
            self.size = size
            self.sha256 = sha256

    def record_position(self, position: tuple[float, float] | None) -> None:
        """Record where the stored file says it was taken, or None for nowhere."""
        with self.changing():
            self.position = position

    def promote(self) -> None:
        """Transition from staged to attached."""
        if self.status is not MediaStatus.STAGED:
            raise ValidationError(
                f"cannot promote a {self.status.value!r} asset; must be staged"
            )
        self.status = MediaStatus.ATTACHED
        self.touch()

    def mark_thumbnail_generated(
        self,
        *,
        sha256: str,
        width: int,
        height: int,
        sizes: tuple[int, ...] = (),
    ) -> None:
        """Record that a thumbnail has been generated for this asset.

        `sha256` is the hash of the thumbnail's own bytes, not the
        original's - thumbnails are cached under it independently so
        that regenerating one (e.g. a thumbnailing bug fix) changes its
        cache key even though the original file's `sha256` never does.
        `width` and `height` are the thumbnail's, so a page can reserve the
        picture's shape before any of it has loaded. `sizes` are the larger
        thumbnails stored with it.
        """
        self.has_thumbnail = True
        self.thumbnail_sizes = sizes
        self.thumbnail_sha256 = sha256
        self.thumbnail_width = width
        self.thumbnail_height = height

    def reclaim(self) -> None:
        """Transition from orphaned back to attached, when a file is put back."""
        if self.status is not MediaStatus.ORPHANED:
            raise ValidationError(
                f"cannot reclaim a {self.status.value!r} asset; must be orphaned"
            )
        self.status = MediaStatus.ATTACHED
        self.touch()

    def orphan(self) -> None:
        """Transition from attached to orphaned."""
        if self.status is not MediaStatus.ATTACHED:
            raise ValidationError(
                f"cannot orphan a {self.status.value!r} asset; must be attached"
            )
        self.status = MediaStatus.ORPHANED
        self.touch()
