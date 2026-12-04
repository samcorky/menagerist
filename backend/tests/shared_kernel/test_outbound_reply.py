"""The checked reply every outbound caller reads its answer through."""

from datetime import UTC, datetime
from http import HTTPStatus

import pytest
import time_machine

from app.shared_kernel.outbound_http import (
    InMemoryOutboundHttp,
    OutboundFailure,
    OutboundHttpError,
    OutboundResponse,
)
from app.shared_kernel.outbound_reply import (
    OutboundReplyError,
    ReplyProblem,
    checked_get,
    json_array,
    json_object,
)

URL = "https://api.example/things"
HOST = "api.example"


def served(
    url: str = URL, *, status: int = HTTPStatus.OK, body: bytes = b"{}"
) -> OutboundResponse:
    """A canned reply."""
    return OutboundResponse(url=url, status=status, body=body)


async def test_a_success_is_returned_and_the_arguments_are_passed_through() -> None:
    """What the caller asked for reaches the client untouched."""
    http = InMemoryOutboundHttp()
    http.reply(URL, served())

    response = await checked_get(
        http,
        URL,
        host=HOST,
        headers={"Accept": "application/json"},
        params={"q": "x", "n": 3},
        max_bytes=100,
        admin_configured=True,
    )

    assert response.status == HTTPStatus.OK
    sent = http.requests[0]
    assert sent.headers == {"Accept": "application/json"}
    assert sent.params == {"q": "x", "n": 3}
    assert sent.max_bytes == 100
    assert sent.admin_configured is True


@pytest.mark.parametrize("failure", list(OutboundFailure))
async def test_a_transport_failure_keeps_its_detail(failure: OutboundFailure) -> None:
    """A timeout stays a timeout, so a caller can still tell it from the rest."""
    http = InMemoryOutboundHttp()
    http.reply(URL, OutboundHttpError(failure))

    with pytest.raises(OutboundReplyError) as caught:
        await checked_get(http, URL, host=HOST)

    assert caught.value.problem is ReplyProblem.FAILED
    assert caught.value.failure is failure
    assert caught.value.status is None


async def test_another_hosts_error_page_is_off_host_not_a_status() -> None:
    """The host is checked before the status."""
    http = InMemoryOutboundHttp()
    http.reply(
        URL, served("https://evil.example/x", status=HTTPStatus.SERVICE_UNAVAILABLE)
    )

    with pytest.raises(OutboundReplyError) as caught:
        await checked_get(http, URL, host=HOST)

    assert caught.value.problem is ReplyProblem.OFF_HOST


async def test_no_host_means_any_host_is_accepted() -> None:
    """GHCR serves blobs by redirecting to another host."""
    http = InMemoryOutboundHttp()
    http.reply(URL, served("https://blobs.example/x"))

    response = await checked_get(http, URL, host=None)

    assert response.url == "https://blobs.example/x"


@pytest.mark.parametrize(
    ("status", "problem"),
    [
        (HTTPStatus.NOT_FOUND, ReplyProblem.NOT_FOUND),
        (HTTPStatus.TOO_MANY_REQUESTS, ReplyProblem.RATE_LIMITED),
        (HTTPStatus.INTERNAL_SERVER_ERROR, ReplyProblem.SERVER_ERROR),
        (HTTPStatus.BAD_GATEWAY, ReplyProblem.SERVER_ERROR),
        (HTTPStatus.SERVICE_UNAVAILABLE, ReplyProblem.SERVER_ERROR),
        (HTTPStatus.UNAUTHORIZED, ReplyProblem.REFUSED),
        (HTTPStatus.FORBIDDEN, ReplyProblem.REFUSED),
        (HTTPStatus.BAD_REQUEST, ReplyProblem.REFUSED),
        (HTTPStatus.NO_CONTENT, ReplyProblem.REFUSED),
        (HTTPStatus.MOVED_PERMANENTLY, ReplyProblem.REFUSED),
    ],
)
async def test_each_status_has_its_problem(
    status: HTTPStatus, problem: ReplyProblem
) -> None:
    """Every status that is not a success says what went wrong."""
    http = InMemoryOutboundHttp()
    http.reply(URL, served(status=status))

    with pytest.raises(OutboundReplyError) as caught:
        await checked_get(http, URL, host=HOST)

    assert caught.value.problem is problem
    assert caught.value.status == status
    assert caught.value.failure is None


async def test_a_status_the_caller_asked_for_is_returned() -> None:
    """A caller can take a status itself; the others still raise."""
    wanted = {HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND}
    http = InMemoryOutboundHttp()
    for path, status in [
        ("a", HTTPStatus.FORBIDDEN),
        ("b", HTTPStatus.NOT_FOUND),
        ("c", HTTPStatus.TOO_MANY_REQUESTS),
    ]:
        http.reply(
            f"https://{HOST}/{path}", served(f"https://{HOST}/{path}", status=status)
        )

    for path, status in [("a", HTTPStatus.FORBIDDEN), ("b", HTTPStatus.NOT_FOUND)]:
        got = await checked_get(
            http, f"https://{HOST}/{path}", host=HOST, also_return=wanted
        )
        assert got.status == status
    with pytest.raises(OutboundReplyError) as caught:
        await checked_get(http, f"https://{HOST}/c", host=HOST, also_return=wanted)
    assert caught.value.problem is ReplyProblem.RATE_LIMITED


def test_json_object_reads_an_object() -> None:
    """An object body comes back as a dict."""
    assert json_object(served(body=b'{"a": 1}')) == {"a": 1}


def test_json_array_reads_an_array() -> None:
    """An array body comes back as a list."""
    assert json_array(served(body=b'[1, "b"]')) == [1, "b"]


@pytest.mark.parametrize("body", [b"", b"<html>", b"[]", b"null", b"3", b"\xff\xfe"])
def test_json_object_refuses_anything_else(body: bytes) -> None:
    """Garbage and the other shape are unreadable, never a JSONDecodeError."""
    with pytest.raises(OutboundReplyError) as caught:
        json_object(served(body=body))

    assert caught.value.problem is ReplyProblem.UNREADABLE


@pytest.mark.parametrize("body", [b"", b"<html>", b"{}", b"null", b"3", b"\xff\xfe"])
def test_json_array_refuses_anything_else(body: bytes) -> None:
    """Garbage and the other shape are unreadable, never a JSONDecodeError."""
    with pytest.raises(OutboundReplyError) as caught:
        json_array(served(body=body))

    assert caught.value.problem is ReplyProblem.UNREADABLE


def test_deeply_nested_json_is_unreadable_not_a_crash() -> None:
    """A hostile body cannot blow the stack."""
    with pytest.raises(OutboundReplyError) as caught:
        json_object(served(body=b"[" * 100_000))

    assert caught.value.problem is ReplyProblem.UNREADABLE


@pytest.mark.parametrize(
    ("header", "seconds"),
    [
        ("120", 120),
        (" 7 ", 7),
        ("Fri, 04 Dec 2026 12:00:30 GMT", 30),
        ("Fri, 04 Dec 2026 11:00:00 GMT", None),
        ("0", None),
        ("-5", None),
        ("soon", None),
        ("9" * 5000, None),
    ],
)
@time_machine.travel(datetime(2026, 12, 4, 12, 0, tzinfo=UTC), tick=False)
async def test_a_refusal_says_how_long_to_wait(
    header: str, seconds: int | None
) -> None:
    """`Retry-After` is read as seconds or a date; anything else is ignored."""
    http = InMemoryOutboundHttp()
    http.reply(
        URL,
        OutboundResponse(
            url=URL,
            status=HTTPStatus.TOO_MANY_REQUESTS,
            headers={"retry-after": header},
        ),
    )

    with pytest.raises(OutboundReplyError) as caught:
        await checked_get(http, URL, host=HOST)

    assert caught.value.retry_after == seconds


@pytest.mark.parametrize(
    ("status", "seconds"),
    [
        (HTTPStatus.SERVICE_UNAVAILABLE, 60),
        (HTTPStatus.INTERNAL_SERVER_ERROR, None),
        (HTTPStatus.NOT_FOUND, None),
    ],
)
async def test_only_a_busy_or_unavailable_reply_asks_for_a_wait(
    status: HTTPStatus, seconds: int | None
) -> None:
    """429 and 503 are the replies the header is meant for."""
    http = InMemoryOutboundHttp()
    http.reply(
        URL, OutboundResponse(url=URL, status=status, headers={"retry-after": "60"})
    )

    with pytest.raises(OutboundReplyError) as caught:
        await checked_get(http, URL, host=HOST)

    assert caught.value.retry_after == seconds
