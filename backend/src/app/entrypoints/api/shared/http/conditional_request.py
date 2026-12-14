from datetime import UTC
from typing import Annotated

from fastapi import Depends
from starlette.requests import Request  # noqa: TC002 - FastAPI resolves this at runtime
from starlette.responses import Response

from app.shared_kernel.etag import ETaggable, etag_from_entity

from .http_headers import http_date, parse_http_date
from .parameters import IfMatch, IfNoneMatch  # noqa: TC001 - FastAPI resolves these at runtime
from .problem_response import precondition_failed_response


def _unweak(value: str) -> str:
    """Strip a leading `W/` so weak and strong forms of the same tag compare equal."""
    return value[2:] if value.startswith("W/") else value


def etag_matches(header: str | None, etag: str) -> bool:
    """Weak-compare an If-None-Match header (list, W/ prefix, `*`) with `etag`.

    Weak, because a response compressed on the way out carries the weak form of its
    tag (RFC 9110 8.8.3.3), and that is what comes back.
    """
    if not header:
        return False
    candidates = [part.strip() for part in header.split(",")]
    return "*" in candidates or any(_unweak(c) == _unweak(etag) for c in candidates)


class ConditionalRequest:
    """Handles conditional GET (304) and PATCH (412) via ETag / Last-Modified."""

    def __init__(self, request: Request, response: Response) -> None:
        self._req = request
        self._res = response

    def check_get(
        self,
        entity: ETaggable,
        extra: str | None = None,
        *,
        honour_if_modified_since: bool = True,
    ) -> Response | None:
        """Set ETag/Last-Modified on the outgoing response.

        Returns a 304 Response if the client's copy is current, else None.
        Pass `honour_if_modified_since=False` when the body can change without
        `updated_at` moving, so only If-None-Match can give a 304.
        """
        etag = etag_from_entity(entity, extra)
        last_mod = http_date(entity.updated_at)
        self._res.headers["ETag"] = etag
        self._res.headers["Last-Modified"] = last_mod
        self._res.headers["Cache-Control"] = "private, no-cache"

        if_none_match = self._req.headers.get("If-None-Match")
        if if_none_match:
            # RFC 9110 13.1.3: If-Modified-Since is ignored when If-None-Match is sent.
            if if_none_match == "*" or _unweak(if_none_match) == _unweak(etag):
                return Response(
                    status_code=304, headers={"ETag": etag, "Last-Modified": last_mod}
                )
            return None

        if_modified_since = self._req.headers.get("If-Modified-Since")
        if if_modified_since and honour_if_modified_since:
            since = parse_http_date(if_modified_since)
            utc_updated = entity.updated_at.astimezone(UTC)
            # Compare at second resolution. RFC 1123 omits sub-second precision.
            if since and utc_updated.replace(microsecond=0) <= since.astimezone(UTC):
                return Response(
                    status_code=304,
                    headers={"ETag": etag, "Last-Modified": last_mod},
                )

        return None

    def check_patch(
        self, current: ETaggable, extra: str | None = None
    ) -> Response | None:
        """Return 412 if If-Match or If-Unmodified-Since fails, else None."""
        if_match = self._req.headers.get("If-Match")
        if_unmodified_since = self._req.headers.get("If-Unmodified-Since")
        if not if_match and not if_unmodified_since:
            return None

        etag = etag_from_entity(current, extra)

        if if_match and if_match != "*" and _unweak(if_match) != _unweak(etag):
            return precondition_failed_response(str(self._req.url), etag)

        # RFC 9110 13.1.4: If-Unmodified-Since is ignored when If-Match is sent.
        if if_unmodified_since and not if_match:
            since = parse_http_date(if_unmodified_since)
            utc_updated = current.updated_at.astimezone(UTC)
            # Compare at second resolution. RFC 1123 omits sub-second precision.
            if since and utc_updated.replace(microsecond=0) > since.astimezone(UTC):
                return precondition_failed_response(str(self._req.url), etag)

        return None

    def set_response_etag(self, entity: ETaggable, extra: str | None = None) -> None:
        """Attach ETag/Last-Modified to the response after a successful mutation."""
        self._res.headers["ETag"] = etag_from_entity(entity, extra)
        self._res.headers["Last-Modified"] = http_date(entity.updated_at)


# The header parameters only declare the headers in OpenAPI, so clients see them;
# `ConditionalRequest` reads the values from the request itself.


def get_conditional_get(
    request: Request,
    response: Response,
    if_none_match: IfNoneMatch = None,
) -> ConditionalRequest:
    """Provide a ConditionalRequest for a GET that can answer 304."""
    return ConditionalRequest(request, response)


def get_conditional_patch(
    request: Request,
    response: Response,
    if_match: IfMatch = None,
) -> ConditionalRequest:
    """Provide a ConditionalRequest for a PATCH that can answer 412."""
    return ConditionalRequest(request, response)


ConditionalGetDep = Annotated[ConditionalRequest, Depends(get_conditional_get)]
ConditionalPatchDep = Annotated[ConditionalRequest, Depends(get_conditional_patch)]
