"""Reading an outbound reply once, so no caller repeats the same four checks.

Every `OutboundHttp` caller does the same steps in the same order: make the request,
turn a transport failure into its own error, check the reply came from the host it
trusts, classify the status and parse the JSON. `checked_get` and `json_object` /
`json_array` do those steps and raise one neutral `OutboundReplyError`; the caller
maps its `ReplyProblem` onto its own domain errors and does its own logging, so the
helper never logs an address or a query.
"""

import json
import math
from datetime import UTC, datetime
from enum import StrEnum
from http import HTTPStatus
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from app.shared_kernel.errors import InfrastructureError
from app.shared_kernel.outbound_http import (
    OutboundFailure,
    OutboundHttp,
    OutboundHttpError,
    OutboundResponse,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping


# The date a `Retry-After` header may carry, the one format HTTP lets a sender use.
_HTTP_DATE = "%a, %d %b %Y %H:%M:%S GMT"
# The statuses `Retry-After` is meant for.
_ASKS_TO_WAIT = frozenset(
    {HTTPStatus.TOO_MANY_REQUESTS, HTTPStatus.SERVICE_UNAVAILABLE}
)


class ReplyProblem(StrEnum):
    """Why a reply could not be used."""

    FAILED = "failed"
    OFF_HOST = "off_host"
    NOT_FOUND = "not_found"
    RATE_LIMITED = "rate_limited"
    SERVER_ERROR = "server_error"
    REFUSED = "refused"
    UNREADABLE = "unreadable"


class OutboundReplyError(InfrastructureError):
    """A reply was missing, from the wrong place, an error status or not readable.

    `failure` is set only for `FAILED`, and `status` only for the status problems.
    `retry_after` is the seconds a 429 or 503 asked the caller to wait.
    """

    def __init__(
        self,
        problem: ReplyProblem,
        *,
        failure: OutboundFailure | None = None,
        status: int | None = None,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(problem.value)
        self.problem = problem
        self.failure = failure
        self.status = status
        self.retry_after = retry_after


async def checked_get(
    http: OutboundHttp,
    url: str,
    *,
    host: str | None,
    headers: Mapping[str, str] | None = None,
    params: Mapping[str, str | int] | None = None,
    max_bytes: int | None = None,
    admin_configured: bool = False,
    also_return: Collection[int] = (),
) -> OutboundResponse:
    """Fetch `url` and return the reply only if it is one the caller can read.

    Checks run in order: the transport, then `host` (pass `None` to accept any host,
    as a registry that redirects blobs elsewhere needs), then the status. A status in
    `also_return` comes back as it is, for a caller that treats it specially.

    Raises:
        OutboundReplyError: With the problem that stopped the reply being used.
    """
    try:
        response = await http.get(
            url,
            headers=headers,
            params=params,
            max_bytes=max_bytes,
            admin_configured=admin_configured,
        )
    except OutboundHttpError as exc:
        raise OutboundReplyError(ReplyProblem.FAILED, failure=exc.failure) from exc
    return _readable(response, host, also_return)


async def checked_post(
    http: OutboundHttp,
    url: str,
    *,
    host: str,
    content: bytes,
    headers: Mapping[str, str] | None = None,
    max_bytes: int | None = None,
    also_return: Collection[int] = (),
) -> OutboundResponse:
    """Send `content` to `url`, checking the reply as `checked_get` does.

    Raises:
        OutboundReplyError: With the problem that stopped the reply being used.
    """
    try:
        response = await http.post(
            url, content=content, headers=headers, max_bytes=max_bytes
        )
    except OutboundHttpError as exc:
        raise OutboundReplyError(ReplyProblem.FAILED, failure=exc.failure) from exc
    return _readable(response, host, also_return)


def _readable(
    response: OutboundResponse, host: str | None, also_return: Collection[int]
) -> OutboundResponse:
    if host is not None and urlsplit(response.url).hostname != host:
        raise OutboundReplyError(ReplyProblem.OFF_HOST)
    status = response.status
    if status == HTTPStatus.OK or status in also_return:
        return response
    wait = retry_after_of(response) if status in _ASKS_TO_WAIT else None
    raise OutboundReplyError(_problem_for(status), status=status, retry_after=wait)


def retry_after_of(response: OutboundResponse) -> int | None:
    """The seconds a `Retry-After` header asks for, or `None` when it asks nothing.

    The header is a number of seconds or a date; anything else is ignored.
    """
    value = response.headers.get("retry-after", "").strip()
    try:
        if value.isascii() and value.isdigit():
            seconds = int(value)
        else:
            until = datetime.strptime(value, _HTTP_DATE).replace(tzinfo=UTC)
            seconds = math.ceil((until - datetime.now(UTC)).total_seconds())
    except ValueError:
        return None
    return seconds if seconds > 0 else None


def json_object(response: OutboundResponse) -> dict[str, object]:
    """Parse the body as a JSON object."""
    body = _parse(response)
    if not isinstance(body, dict):
        raise OutboundReplyError(ReplyProblem.UNREADABLE)
    return body


def json_array(response: OutboundResponse) -> list[object]:
    """Parse the body as a JSON array."""
    body = _parse(response)
    if not isinstance(body, list):
        raise OutboundReplyError(ReplyProblem.UNREADABLE)
    return body


def _parse(response: OutboundResponse) -> object:
    try:
        return json.loads(response.body)
    except (ValueError, RecursionError) as exc:
        raise OutboundReplyError(ReplyProblem.UNREADABLE) from exc


def _problem_for(status: int) -> ReplyProblem:
    if status == HTTPStatus.NOT_FOUND:
        return ReplyProblem.NOT_FOUND
    if status == HTTPStatus.TOO_MANY_REQUESTS:
        return ReplyProblem.RATE_LIMITED
    if status >= HTTPStatus.INTERNAL_SERVER_ERROR:
        return ReplyProblem.SERVER_ERROR
    return ReplyProblem.REFUSED
