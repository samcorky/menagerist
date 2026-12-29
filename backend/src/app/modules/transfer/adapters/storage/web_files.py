"""Fetching an import's files from the web, through the one safe outbound client."""

import mimetypes
import re
from typing import TYPE_CHECKING, Final
from urllib.parse import unquote, urlsplit

import structlog

from app.modules.transfer.ports.web_files import WebFile
from app.shared_kernel.outbound_http import OutboundFailure, OutboundService
from app.shared_kernel.outbound_reply import OutboundReplyError, checked_get

if TYPE_CHECKING:
    from app.shared_kernel.outbound_http import OutboundHttp

logger = structlog.get_logger()

_UNREADABLE: Final = "that address couldn't be read just now"
_TOO_LARGE: Final = "that file is larger than uploads may be"
_WEB_PAGE: Final = "that address is a web page, not a file"
_UNSAFE: Final = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
_MAX_NAME: Final = 120


class OutboundWebFiles:
    """Fetches one address at a time, so a site is never asked twice at once.

    The client refuses private and internal addresses, checked on the address it
    connects to and again on every redirect, within its overall deadline.
    """

    def __init__(self, http: OutboundHttp, *, max_bytes: int) -> None:
        """Initialise with the outbound client and the largest file to fetch."""
        self._http = http.for_service(OutboundService.IMPORT_FILE)
        self._max_bytes = max_bytes

    async def fetch(self, url: str) -> WebFile | str:
        """Return the file at `url`, or why it could not be had."""
        try:
            reply = await checked_get(
                self._http, url, host=None, max_bytes=self._max_bytes
            )
        except OutboundReplyError as error:
            logger.info("import file not fetched", problem=error.problem)
            if error.failure is OutboundFailure.TOO_LARGE:
                return _TOO_LARGE
            return _UNREADABLE
        declared = (reply.headers.get("content-type") or "").partition(";")[0]
        declared = declared.strip().casefold()
        if declared in {"text/html", "application/xhtml+xml"}:
            return _WEB_PAGE
        filename = file_name(reply.url or url)
        guessed, _ = mimetypes.guess_type(filename)
        return WebFile(
            content_type=declared or guessed or "application/octet-stream",
            filename=filename,
            body=reply.body,
        )


def file_name(url: str) -> str:
    """The last part of an address's path, safe to store; `Linked file` without one."""
    last = unquote(urlsplit(url).path.rstrip("/").rpartition("/")[2])
    name = " ".join(_UNSAFE.sub(" ", last).split())
    return name[:_MAX_NAME] or "Linked file"
