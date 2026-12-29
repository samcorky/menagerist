import filetype  # type: ignore[import-untyped]

from app.modules.media.ports.content_sniffer import SniffedType


class FiletypeSniffer:
    """Reads a file's type from its magic bytes, as uploads are checked."""

    def sniff(self, head: bytes) -> SniffedType | None:
        """The type `head` begins, or None when it is no file type known."""
        kind = filetype.guess(head)
        if kind is None:
            return None
        return SniffedType(content_type=kind.mime, extension=kind.extension)
