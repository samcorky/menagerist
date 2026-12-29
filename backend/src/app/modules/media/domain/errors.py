from app.shared_kernel.errors import (
    ConflictError,
    NotFoundError,
    UnavailableError,
    ValidationError,
)


class MediaAssetNotFoundError(NotFoundError):
    """Raised when a requested media asset does not exist."""


class MediaFileTooLargeError(ValidationError):
    """Raised when an upload exceeds the configured maximum file size."""


class ImageTooLargeError(ValidationError):
    """Raised when an image has more pixels than can be safely decoded."""


class MediaAttachmentNotFoundError(NotFoundError):
    """Raised when a requested media attachment record does not exist."""


class UnsupportedMediaTypeError(ValidationError):
    """Raised when a file's content-type is not permitted for the attachment target."""


class ThumbnailNotAvailableError(NotFoundError):
    """Raised when a thumbnail is requested for an asset that has none."""


COVER_ALREADY_SET_MESSAGE = "This item already has a cover. Set another image as the cover instead, or clear the cover first."  # noqa: E501


class CoverAlreadySetError(ConflictError):
    """Raised when a cover is attached to an item that already has one."""

    def __init__(self) -> None:
        super().__init__(COVER_ALREADY_SET_MESSAGE)


class AttachTargetNotFoundError(NotFoundError):
    """Raised when the entity to attach media to is missing or not visible."""


class LinkNotFoundError(NotFoundError):
    """Raised when an item has no web address in the link field named."""


class NotAFileError(ValidationError):
    """Raised when a link leads to a web page or anything else that is no file."""


class LinkUnreachableError(UnavailableError):
    """Raised when the address a link holds cannot be read just now."""
