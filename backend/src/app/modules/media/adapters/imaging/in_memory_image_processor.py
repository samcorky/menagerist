from app.modules.media.domain.errors import ImageTooLargeError
from app.modules.media.ports.image_processor import ImageProcessorPort, ThumbnailResult


class InMemoryImageProcessor:
    """In-memory image processor test double for unit tests."""

    def __init__(
        self,
        *,
        generate_result: bool = True,
        fake_thumbnail_bytes: bytes = b"fake-webp-thumbnail",
        too_large: bool = False,
        longest_side: int = 320,
    ) -> None:
        # The picture's own longest side: a thumbnail is never bigger than it.
        self._longest_side = longest_side
        self._generate_result = generate_result
        self._too_large = too_large
        self._fake_thumbnail_bytes = fake_thumbnail_bytes

    @staticmethod
    def read_location(data: bytes) -> tuple[float, float] | None:
        """A file holding the `GPS` marker was taken at one fixed point."""
        return (51.5074, -0.1278) if b"GPS" in data else None

    @staticmethod
    def remove_location(data: bytes) -> bytes | None:
        """Treat a `GPS` marker as the location, blanking it in place."""
        return data.replace(b"GPS", b"   ") if b"GPS" in data else None

    def generate_thumbnail(
        self, data: bytes, *, max_dimension: int = 320
    ) -> ThumbnailResult | None:
        """Return a synthetic 4:3 thumbnail, None for failure, or raise if too large."""
        if self._too_large:
            raise ImageTooLargeError("That image has too many pixels.")
        if not self._generate_result or not data:
            return None
        width = min(max_dimension, self._longest_side)
        return ThumbnailResult(
            data=self._fake_thumbnail_bytes, width=width, height=width * 3 // 4
        )


# Verify port protocol conformance at module load
_: type[ImageProcessorPort] = InMemoryImageProcessor
