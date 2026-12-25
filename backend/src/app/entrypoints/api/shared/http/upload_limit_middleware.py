import asyncio
import json
from typing import TYPE_CHECKING, Any

from starlette.datastructures import Headers

from app.entrypoints.api.shared.http.problem_response import problem_response
from app.modules.identity.domain.avatar import MAX_AVATAR_BYTES
from app.modules.transfer.domain.item_import import ImportKind, import_kind
from app.modules.transfer.domain.tabular import MAX_IMPORT_BYTES
from app.platform.config import get_backup_settings, get_media_settings
from app.platform.config.transfer import get_transfer_settings

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Multipart boundaries and the small form fields come on top of the file.
_OVERHEAD_ALLOWANCE = 64 * 1024

# After answering without reading the whole body, the rest is read and thrown
# away so a proxy still writing it sees a reply, not a broken pipe (a 502).
# Bounded by bytes and time so an anonymous client cannot hold a worker.
_DRAIN_BYTES = 256 * 1024 * 1024
_DRAIN_SECONDS = 30.0

_UPLOAD_PATHS = frozenset({"/api/v1/media", "/api/v1/media/attachments"})
_AVATAR_PATH = "/api/v1/me/avatar"
_IMPORT_FILES_PATH = "/api/v1/imports/items"
_BACKUP_PATHS = frozenset(
    {
        "/api/v1/backups/upload",
        "/api/v1/backups/restore",
        "/api/v1/me/import",
    }
)

PAYLOAD_TOO_LARGE_RESPONSE: dict[int | str, dict[str, Any]] = problem_response(
    413,
    "The request body is larger than the upload limit.",
    "Payload Too Large",
    "The upload is larger than this server allows.",
)


def _limit_for(scope: Scope) -> int | None:
    """The byte limit for a guarded upload route, or `None` for anything else."""
    if scope["type"] != "http":
        return None
    method, path = scope["method"], scope["path"]
    if method == "PUT" and path == _AVATAR_PATH:
        return MAX_AVATAR_BYTES + _OVERHEAD_ALLOWANCE
    if method != "POST":
        return None
    if path in _BACKUP_PATHS:
        return get_backup_settings().max_upload_size
    if path == _IMPORT_FILES_PATH:
        # A CSV has a small limit; the exported files that carry pictures have not.
        content_type = Headers(scope=scope).get("content-type")
        if import_kind(content_type) is ImportKind.CSV:
            return MAX_IMPORT_BYTES
        return get_transfer_settings().max_file_size
    if path in _UPLOAD_PATHS:
        return get_media_settings().max_upload_size + _OVERHEAD_ALLOWANCE
    return None


async def _refuse(scope: Scope, send: Send) -> None:
    body = json.dumps(
        {
            "type": "about:blank",
            "title": "Payload Too Large",
            "status": 413,
            "detail": "The upload is larger than this server allows.",
            "instance": scope["path"],
        }
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/problem+json"),
                (b"content-length", str(len(body)).encode()),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


async def _drain(receive: Receive) -> None:
    """Read and discard the rest of the request body, up to a byte and time bound."""
    remaining = _DRAIN_BYTES
    try:
        async with asyncio.timeout(_DRAIN_SECONDS):
            while remaining >= 0:
                message = await receive()
                if message["type"] != "http.request" or not message.get(
                    "more_body", False
                ):
                    return
                remaining -= len(message.get("body", b""))
    except TimeoutError:
        return


class _BodyCounter:
    """Counts a request body as it is read and swaps in a 413 once over `limit`.

    FastAPI turns any error raised while reading the form into a 400, so after
    the cut-off the app is told the client disconnected and whatever it then
    sends is replaced by one 413.
    """

    def __init__(self, scope: Scope, receive: Receive, send: Send, limit: int) -> None:
        self._scope = scope
        self._receive = receive
        self._send = send
        self._limit = limit
        self._received = 0
        self._exceeded = False
        self._refused = False
        self._body_ended = False

    async def receive(self) -> Message:
        if self._exceeded:
            return {"type": "http.disconnect"}
        message = await self._receive()
        if message["type"] != "http.request" or not message.get("more_body", False):
            self._body_ended = True
        if message["type"] == "http.request":
            self._received += len(message.get("body", b""))
            self._exceeded = self._received > self._limit
            if self._exceeded:
                return {"type": "http.disconnect"}
        return message

    async def send(self, message: Message) -> None:
        if not self._exceeded:
            await self._send(message)
        else:
            await self.finish()

    async def finish(self) -> None:
        """Send the 413 once if the body went over the limit."""
        if self._exceeded and not self._refused:
            self._refused = True
            await _refuse(self._scope, self._send)

    async def drain(self) -> None:
        """Discard what is left of the body if the app never read it all."""
        if not self._body_ended:
            await _drain(self._receive)


class UploadLimitMiddleware:
    """Refuse an oversize upload before the multipart body is parsed.

    FastAPI reads and spools the whole form before it runs any dependency, so
    without this an anonymous client could fill the disk with a body that is
    only rejected, as unauthenticated, afterwards. A declared `Content-Length`
    over the limit is refused without reading; a body with no length (chunked)
    is counted as it arrives and aborted once it passes the limit. Whenever the
    reply goes out with part of the body unread, the remainder is then drained
    (bounded) before the connection closes, so a reverse proxy gets the reply.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass other requests on untouched; guard the upload routes."""
        limit = _limit_for(scope)
        if limit is None:
            await self._app(scope, receive, send)
            return

        declared = Headers(scope=scope).get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > limit:
            await _refuse(scope, send)
            await _drain(receive)
            return

        counter = _BodyCounter(scope, receive, send, limit)
        await self._app(scope, counter.receive, counter.send)
        await counter.finish()
        await counter.drain()
