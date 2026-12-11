from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, kw_only=True)
class ThumbnailResult:
    """A generated thumbnail's encoded bytes and pixel dimensions."""

    data: bytes
    width: int
    height: int


class ImageProcessorPort(Protocol):
    """Port for reading and rewriting raw image bytes."""

    def read_location(self, data: bytes) -> tuple[float, float] | None:
        """Return the (latitude, longitude) the file records, or None."""
        ...

    def remove_location(self, data: bytes) -> bytes | None:
        """Return the file without where it was taken, or None if it says nothing.

        Nothing but the location changes: the picture is not re-encoded.
        """
        ...

    def generate_thumbnail(
        self, data: bytes, *, max_dimension: int = 320
    ) -> ThumbnailResult | None:
        """Return a downscaled WEBP thumbnail, or None if undecodable.

        Raises:
            ImageTooLargeError: If the image has too many pixels to decode safely.
        """
        ...
