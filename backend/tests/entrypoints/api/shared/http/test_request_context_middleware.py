from typing import TYPE_CHECKING

import pytest
import structlog
from fastapi import APIRouter, FastAPI
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.http.request_context_middleware import (
    RequestContextMiddleware,
)

if TYPE_CHECKING:
    from starlette.requests import Request


async def _echo_context(_request: Request) -> JSONResponse:
    """Test-only endpoint that reports what's bound in structlog's contextvars."""
    return JSONResponse(dict(structlog.contextvars.get_contextvars()))


def _context_probe_app() -> Starlette:
    app = Starlette(routes=[Route("/context", _echo_context)])
    app.add_middleware(RequestContextMiddleware)
    return app


def test_response_carries_generated_request_id() -> None:
    """A request with no `Request-Id` gets one minted and echoed back."""
    client = TestClient(create_app())

    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.headers["request-id"]


def test_inbound_request_id_is_reused() -> None:
    """A caller-supplied `Request-Id` is echoed back unchanged, not replaced."""
    client = TestClient(create_app())

    response = client.get("/api/health", headers={"Request-Id": "abc-123"})

    assert response.headers["request-id"] == "abc-123"


def test_each_request_gets_a_distinct_generated_id() -> None:
    """Two requests with no inbound header mint two different IDs."""
    client = TestClient(create_app())

    first = client.get("/api/health")
    second = client.get("/api/health")

    assert first.headers["request-id"] != second.headers["request-id"]


def test_request_id_is_bound_into_structlog_context_during_the_request() -> None:
    """Application code can read `request_id` off structlog's contextvars."""
    client = TestClient(_context_probe_app())

    response = client.get("/context", headers={"Request-Id": "probe-id"})

    assert response.json()["request_id"] == "probe-id"


def test_contextvars_are_cleared_between_requests() -> None:
    """One request's bound `request_id` must not leak into the next request."""
    client = TestClient(_context_probe_app())

    client.get("/context", headers={"Request-Id": "first-request"})
    second = client.get("/context")

    assert second.json()["request_id"] != "first-request"


def test_non_http_scope_passes_through_untouched() -> None:
    """Non-HTTP ASGI scopes (e.g. lifespan) bypass request-id binding entirely."""
    with TestClient(_context_probe_app()) as client:
        # Entering the context manager drives the lifespan protocol; if the
        # middleware mishandled a non-"http" scope type, startup would fail here.
        response = client.get("/context")
        assert response.status_code == 200


def _counted(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, int]]:
    """Capture what the middleware reports for each API request."""
    calls: list[tuple[str, str, int]] = []
    monkeypatch.setattr(
        "app.entrypoints.api.shared.http.request_context_middleware.record_request",
        lambda method, route, status, seconds: calls.append((method, route, status)),
    )
    return calls


def _nested_app() -> FastAPI:
    """Routers that each add a prefix, as the real app's do."""
    inner = APIRouter(prefix="/v1")

    @inner.get("/things/{thing_id}")
    async def thing(thing_id: str) -> dict[str, str]:
        return {"id": thing_id}

    @inner.get("/health/ping")
    async def ping() -> dict[str, str]:
        return {}

    outer = APIRouter(prefix="/api")
    outer.include_router(inner)
    app = FastAPI()
    app.include_router(outer)
    app.add_middleware(RequestContextMiddleware)
    return app


def test_a_request_is_counted_under_its_full_route_pattern(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The label has the router prefixes and the parameter name, not the value."""
    calls = _counted(monkeypatch)

    TestClient(_nested_app()).get("/api/v1/things/abc-123")

    assert calls == [("GET", "/api/v1/things/{thing_id}", 200)]


def test_a_path_that_matches_no_route_is_one_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A scanner cannot make new series by asking for new paths."""
    calls = _counted(monkeypatch)
    client = TestClient(_nested_app())

    client.get("/api/v1/nothing-here-1")
    client.get("/api/v1/nothing-here-2")

    assert calls == [("GET", "unmatched", 404), ("GET", "unmatched", 404)]


def test_an_unusual_method_is_one_label(monkeypatch: pytest.MonkeyPatch) -> None:
    """A client cannot make new series by inventing methods."""
    calls = _counted(monkeypatch)
    client = TestClient(_nested_app())

    client.request("FOO", "/api/v1/things/a")
    client.request("BAR", "/api/v1/things/a")

    assert [method for method, _route, _status in calls] == ["OTHER", "OTHER"]


def test_probes_and_the_scrape_itself_are_not_counted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Health polling is noise and counting the scrape would change what it reads."""
    calls = _counted(monkeypatch)
    client = TestClient(_nested_app())

    client.get("/api/v1/system/metrics")
    client.get("/api/health/ready")
    client.get("/not-the-api")

    assert calls == []


def test_a_failing_request_is_counted_as_a_server_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An exception that reaches the middleware counts as a 500."""
    calls = _counted(monkeypatch)
    app = _nested_app()

    @app.get("/api/boom")
    async def boom() -> None:
        raise RuntimeError

    with pytest.raises(RuntimeError):
        TestClient(app).get("/api/boom")

    assert calls == [("GET", "/api/boom", 500)]
