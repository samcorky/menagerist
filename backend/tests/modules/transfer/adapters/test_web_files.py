"""Fetching an import's files from web addresses."""

from app.modules.transfer.adapters.storage.in_memory_web_files import (
    UNREADABLE,
    InMemoryWebFiles,
)
from app.modules.transfer.adapters.storage.web_files import OutboundWebFiles, file_name
from app.modules.transfer.ports.web_files import WebFile
from app.shared_kernel.outbound_http import InMemoryOutboundHttp, OutboundResponse

URL = "https://example.com/discs/Alien%20cover.jpg?key=secret"


def _http(
    url: str, body: bytes, content_type: str | None = None
) -> InMemoryOutboundHttp:
    http = InMemoryOutboundHttp()
    headers = {} if content_type is None else {"content-type": content_type}
    http.reply(url, OutboundResponse(url=url, status=200, body=body, headers=headers))
    return http


async def test_a_file_is_named_from_its_address_and_typed_from_its_reply() -> None:
    """The header says what it is; the name comes from the path, never the query."""
    http = _http(URL, b"jpeg bytes", "image/jpeg; charset=x")

    got = await OutboundWebFiles(http, max_bytes=100).fetch(URL)

    assert got == WebFile(
        content_type="image/jpeg", filename="Alien cover.jpg", body=b"jpeg bytes"
    )
    assert http.requests[0].max_bytes == 100


async def test_without_a_type_the_name_says_it() -> None:
    """No content type: the file's name is the guess, then plain bytes."""
    pdf = "https://example.com/manual.pdf"
    bare = "https://example.com/files/"
    http = _http(pdf, b"%PDF")
    http.reply(bare, OutboundResponse(url=bare, status=200, body=b"?"))
    web = OutboundWebFiles(http, max_bytes=100)

    got = await web.fetch(pdf)
    other = await web.fetch(bare)

    assert isinstance(got, WebFile)
    assert got.content_type == "application/pdf"
    assert isinstance(other, WebFile)
    assert (other.filename, other.content_type) == (
        "files",
        "application/octet-stream",
    )


async def test_a_web_page_is_not_a_file() -> None:
    """An address of a page is refused rather than kept as a picture."""
    http = _http(URL, b"<html>", "text/html")

    assert await OutboundWebFiles(http, max_bytes=100).fetch(URL) == (
        "that address is a web page, not a file"
    )


async def test_an_address_that_cannot_be_had_says_why() -> None:
    """Too large, missing, or unreachable, each in the person's words."""
    http = _http(URL, b"x" * 200)
    missing = "https://example.com/gone.jpg"
    http.reply(missing, OutboundResponse(url=missing, status=404))
    web = OutboundWebFiles(http, max_bytes=100)

    assert await web.fetch(URL) == "that file is larger than uploads may be"
    assert await web.fetch(missing) == "that address couldn't be read just now"
    assert await web.fetch("https://example.com/none") == (
        "that address couldn't be read just now"
    )


def test_a_name_is_safe_to_store() -> None:
    """Characters a file name cannot hold become spaces; no path means a stock name."""
    assert file_name("https://e.com/a/b%3Ac%22d.png") == "b c d.png"
    assert file_name("https://e.com") == "Linked file"
    assert len(file_name("https://e.com/" + "a" * 300)) == 120


async def test_the_in_memory_files_answer_what_they_were_given() -> None:
    """Anything else cannot be read, and every address asked is kept."""
    web = InMemoryWebFiles()
    file = WebFile(content_type="image/png", filename="a.png", body=b"png")
    web.serve("https://e.com/a.png", file)

    assert await web.fetch("https://e.com/a.png") == file
    assert await web.fetch("https://e.com/b.png") == UNREADABLE
    assert web.asked == ["https://e.com/a.png", "https://e.com/b.png"]
