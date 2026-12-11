"""Serve the built SvelteKit SPA (adapter-static) from the API process.

Replaces the nginx frontend container. Mounted at ``/`` *after* the API routers,
so anything under ``/api`` is matched by the API first; this only sees the rest.

Behaviour mirrors ``frontend/nginx.conf``:

* ``_app/immutable/*`` (content-hashed)       -> cached for a year, immutable
* other real files (icons, fonts, ...)        -> cached for an hour
* missing files that look like assets         -> 404 (not the HTML shell, which
                                                  would turn a stale hashed asset
                                                  into a confusing JS parse error)
* dotfiles (except ``.well-known``)           -> 404
* unknown ``/api/*`` paths                    -> 404 (never the shell)
* ``/favicon.ico``                            -> 301 ``/favicon.svg``
* any other path (client-side routes)         -> the SPA shell (``200.html``),
                                                  never cached, with the SPA's CSP
* a ``.br``/``.gz`` file beside the asset     -> served instead when the client
                                                  accepts it (adapter-static's
                                                  ``precompress``), so the build,
                                                  not each request, pays for it
* given a branding source, the shell's ``data-branding`` tags are filled per
  request from the instance's branding (``shell_branding.py``) and sent for the
  compression middleware to encode, as the build's own compressed copies of the
  shell hold the defaults

Security headers on the shell are set explicitly. ``SecurityHeadersMiddleware``
uses ``setdefault``, so it fills in the API-oriented defaults (CSP ``default-src
'none'``) only where a response hasn't already chosen its own.
"""

import mimetypes
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse, Response
from starlette.staticfiles import StaticFiles

from app.entrypoints.api.shell_branding import ShellTemplate

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from os import PathLike

    from starlette.types import Scope

    from app.modules.system.domain.branding import Branding
    from app.modules.system.domain.map_tiles import MapTiles

    type BrandingSource = Callable[[], Awaitable[Branding]]
    type TileSource = Callable[[], Awaitable[MapTiles | None]]

# StaticFiles types a file from the system's MIME tables, which not every host maps
# for the web app manifest; browsers will not treat it as one without this type.
mimetypes.add_type("application/manifest+json", ".webmanifest")

_SHELL = "200.html"
_IMMUTABLE_PREFIX = "_app/immutable/"
# Best first: Brotli is smaller than gzip, which every client accepts.
_PRECOMPRESSED = (("br", ".br"), ("gzip", ".gz"))

_IMMUTABLE_CACHE = "public, max-age=31536000, immutable"
_ASSET_CACHE = "public, max-age=3600"
# A browser checks the worker script for a new version on its own schedule, and an hour
# of caching would delay every update by that long. no-cache still revalidates by ETag.
_REVALIDATE = "no-cache"
_REVALIDATED_FILES = frozenset({"service-worker.js"})
# A worker's own requests obey the policy of its script's response. The API default
# (`default-src 'none'`) would block it from fetching the files it precaches.
_WORKER_CSP = "default-src 'none'; connect-src 'self'"
_NO_CACHE = "no-store, no-cache, must-revalidate"
# The worker's last-resort page is hand-written with its own inline style and script,
# and asks `/api/health` whether the server is back. The API default
# (`default-src 'none'`) would leave it unstyled with a dead button, in the worker's
# cached copy as much as a direct visit.
_OFFLINE_PAGE = "offline.html"
_OFFLINE_PAGE_CSP = "; ".join(
    [
        "default-src 'none'",
        "style-src 'unsafe-inline'",
        "script-src 'unsafe-inline'",
        "connect-src 'self'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
    ]
)

_IMG_SRC = "img-src 'self' blob: data:"
_SHELL_CSP = "; ".join(
    [
        "default-src 'self'",
        # The barcode scanner's fallback detector is WebAssembly, for browsers
        # without a native BarcodeDetector; this allows compiling it, not eval.
        "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'",
        "style-src 'self' 'unsafe-inline'",
        "font-src 'self' data: https://fonts.gstatic.com",
        _IMG_SRC,
        "connect-src 'self'",
    ]
)
_SHELL_HEADERS: dict[str, str] = {
    "Cache-Control": _NO_CACHE,
    "Content-Security-Policy": _SHELL_CSP,
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    # The API default denies both; the app's own pages scan barcodes with the camera
    # and fill a location field from the device's position.
    "Permissions-Policy": "geolocation=(self), microphone=(), camera=(self)",
}


def _is_hidden(path: str) -> bool:
    return any(
        part.startswith(".") and part != ".well-known"
        for part in PurePosixPath(path).parts
    )


def _accepted_encodings(header: str) -> set[str]:
    """The content codings an `Accept-Encoding` header allows (`q=0` refuses one)."""
    accepted: set[str] = set()
    for item in header.split(","):
        coding, _, params = item.partition(";")
        if params.replace(" ", "").lower() not in ("q=0", "q=0.0", "q=0.00", "q=0.000"):
            accepted.add(coding.strip().lower())
    return accepted


def _looks_like_asset(path: str) -> bool:
    return "." in PurePosixPath(path).name


def _asset_headers(path: str) -> dict[str, str]:
    """Return the caching (and, for the worker, security) headers of a real file."""
    if path.startswith(_IMMUTABLE_PREFIX):
        return {"Cache-Control": _IMMUTABLE_CACHE}
    if path in _REVALIDATED_FILES:
        return {"Cache-Control": _REVALIDATE, "Content-Security-Policy": _WORKER_CSP}
    if path == _OFFLINE_PAGE:
        return {
            "Cache-Control": _ASSET_CACHE,
            "Content-Security-Policy": _OFFLINE_PAGE_CSP,
        }
    return {"Cache-Control": _ASSET_CACHE}


class SpaStaticFiles(StaticFiles):
    """StaticFiles with SPA-shell fallback and per-path caching.

    With `branding`, the shell's link-preview tags follow the instance's branding.
    """

    def __init__(
        self,
        *,
        directory: str | PathLike[str],
        branding: BrandingSource | None = None,
        public_origin: str | None = None,
        version: str | None = None,
        tiles: TileSource | None = None,
    ) -> None:
        super().__init__(directory=directory)
        self._shell_path = Path(directory) / _SHELL
        self._branding = branding
        self._public_origin = public_origin
        self._version = version
        self._tiles = tiles
        self._template: tuple[int, ShellTemplate] | None = None

    async def get_response(self, path: str, scope: Scope) -> Response:
        """Serve `path`, falling back to the SPA shell for client-side routes."""
        # StaticFiles.get_path() returns OS-specific separators; normalize to
        # "/" since every comparison below (PurePosixPath, _IMMUTABLE_PREFIX)
        # assumes POSIX-style paths regardless of platform.
        path = path.replace("\\", "/")
        if path == "favicon.ico":
            return RedirectResponse("/favicon.svg", status_code=301)
        if _is_hidden(path) or path.startswith("api/") or path == "api":
            raise HTTPException(status_code=404)

        try:
            response = await self._negotiated(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404 or _looks_like_asset(path):
                raise
            if self._branding is not None:
                return await self._branded_shell(self._branding, scope)
            return await self._shell(await self._negotiated(_SHELL, scope))

        if path == _SHELL:
            if self._branding is not None:
                return await self._branded_shell(self._branding, scope)
            return await self._shell(response)

        response.headers.update(_asset_headers(path))
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    async def _negotiated(self, path: str, scope: Scope) -> Response:
        """Serve `path`, or its precompressed sibling when the client accepts one.

        The sibling keeps the original's content type and gets its own ETag, so a
        cached copy is never confused across encodings. A range request gets the
        plain file, as a range of compressed bytes is no use to the client.
        """
        response = await super().get_response(path, scope)
        headers = Headers(scope=scope)
        if response.status_code != 200 or "range" in headers:
            return response
        accepted = _accepted_encodings(headers.get("accept-encoding", ""))
        for encoding, suffix in _PRECOMPRESSED:
            try:
                compressed = await super().get_response(path + suffix, scope)
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
                continue
            compressed.headers["Vary"] = "Accept-Encoding"
            response.headers["Vary"] = "Accept-Encoding"
            if encoding in accepted:
                compressed.headers["Content-Type"] = response.headers["Content-Type"]
                compressed.headers["Content-Encoding"] = encoding
                return compressed
        return response

    def _shell_template(self) -> ShellTemplate:
        """The built shell, parsed again only when the file changes."""
        modified = self._shell_path.stat().st_mtime_ns
        if self._template is None or self._template[0] != modified:
            text = self._shell_path.read_text(encoding="utf-8")
            self._template = (modified, ShellTemplate(text))
        return self._template[1]

    async def _branded_shell(self, source: BrandingSource, scope: Scope) -> Response:
        """The shell with this instance's preview tags.

        Sent uncompressed: the app's compression middleware encodes it like any other
        page, as the build's precompressed copies hold the unbranded tags.
        """
        body = self._shell_template().render(
            await source(),
            origin=self._public_origin,
            path=scope["path"],
            version=self._version,
        )
        return await self._shell(Response(body, media_type="text/html"))

    async def _shell(self, response: Response) -> Response:
        for name, value in _SHELL_HEADERS.items():
            response.headers[name] = value
        # Pictures load from here, and from the map tile host when one is chosen.
        tiles = None if self._tiles is None else await self._tiles()
        if tiles is not None:
            response.headers["Content-Security-Policy"] = _SHELL_CSP.replace(
                _IMG_SRC, f"{_IMG_SRC} {tiles.origin}"
            )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
