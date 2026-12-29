"""Telling a file's type from its first bytes."""

from app.modules.media.adapters.sniffing.filetype_sniffer import FiletypeSniffer
from app.modules.media.ports.content_sniffer import SniffedType


def test_a_pdf_is_known_by_its_first_bytes() -> None:
    """Whatever it is called or claims to be."""
    assert FiletypeSniffer().sniff(b"%PDF-1.7\n...") == SniffedType(
        content_type="application/pdf", extension="pdf"
    )


def test_text_and_nothing_are_no_file_type() -> None:
    """A web page or an empty reply is not a file."""
    assert FiletypeSniffer().sniff(b"<!doctype html><html></html>") is None
    assert FiletypeSniffer().sniff(b"") is None
