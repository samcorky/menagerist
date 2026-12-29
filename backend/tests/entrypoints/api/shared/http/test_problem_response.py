"""Problem mapping for authentication-related domain errors."""

import socket

import pytest
from fastapi import FastAPI
from pydantic import BaseModel, Field
from sqlalchemy.exc import (
    InterfaceError,
    OperationalError,
    TimeoutError as PoolTimeoutError,
)
from starlette.testclient import TestClient
from structlog.testing import capture_logs

from app.entrypoints.api.shared.http.problem_response import register_exception_handlers
from app.shared_kernel.errors import (
    InfrastructureError,
    MenageristError,
    NotFoundError,
    StaleVersionError,
    TooManyRequestsError,
    UnauthenticatedError,
    UnavailableError,
)
from app.shared_kernel.outbound_http import OutboundFailure, OutboundHttpError


def _client(error: Exception) -> TestClient:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/boom")
    async def boom() -> None:
        raise error

    return TestClient(app, raise_server_exceptions=False)


def test_unauthenticated_maps_to_401() -> None:
    """UnauthenticatedError answers 401 with the default problem type."""
    response = _client(UnauthenticatedError("Nope")).get("/boom")

    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == "about:blank"
    assert response.json()["title"] == "UnauthenticatedError"


def test_unavailable_error_maps_to_503() -> None:
    """A service the request depends on being unavailable answers 503."""
    response = _client(UnavailableError("The cat service is not available.")).get(
        "/boom"
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "The cat service is not available."


def test_too_many_requests_maps_to_429_with_retry_after() -> None:
    """TooManyRequestsError answers 429 and sets Retry-After."""
    response = _client(TooManyRequestsError("Slow down", retry_after=90)).get("/boom")

    assert response.status_code == 429
    assert response.headers["retry-after"] == "90"


def test_too_many_requests_without_retry_after_omits_header() -> None:
    """No Retry-After header is sent when the wait is unknown."""
    response = _client(TooManyRequestsError("Slow down")).get("/boom")

    assert response.status_code == 429
    assert "retry-after" not in response.headers


def test_problem_type_is_used_in_the_body() -> None:
    """A subclass can name its own problem type."""
    response = _client(UnauthenticatedError("x")).get("/boom")
    assert response.json()["type"] == "about:blank"

    class _SetupError(UnauthenticatedError):
        problem_type = "setup_required"

    assert _client(_SetupError("x")).get("/boom").json()["type"] == "setup_required"


def test_unhandled_error_text_is_logged_not_returned() -> None:
    """A non-domain exception gives a fixed 500; its text stays in the log."""
    secret = "postgresql://user:hunter2@db/menagerist"
    with capture_logs() as logs:
        response = _client(RuntimeError(secret)).get("/boom")

    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["title"] == "Internal Server Error"
    assert body["detail"] == "An unexpected error occurred."
    assert secret not in response.text
    assert "RuntimeError" not in response.text
    (entry,) = [e for e in logs if e["event"] == "unhandled exception"]
    assert str(entry["exc_info"]) == secret


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (InfrastructureError("connect to 10.0.0.5 refused"), 500),
        (MenageristError("connect to 10.0.0.5 refused"), 500),
        (OutboundHttpError(OutboundFailure.NETWORK), 502),
    ],
)
def test_a_menagerist_error_is_a_logged_warning_that_hides_its_text(
    error: MenageristError, status: int
) -> None:
    """An error we raised on purpose is a warning, and still hides its text."""
    secret = "10.0.0.5"
    with capture_logs() as logs:
        response = _client(error).get("/boom")

    assert response.status_code == status
    assert response.json()["status"] == status
    assert response.json()["detail"] == "An unexpected error occurred."
    assert secret not in response.text
    (entry,) = [e for e in logs if e["event"] == "menagerist error"]
    assert entry["log_level"] == "warning"
    assert not [e for e in logs if e["event"] == "unhandled exception"]


class _Login(BaseModel, extra="forbid"):
    username: str
    password: str = Field(max_length=10)


def test_validation_error_never_echoes_what_was_submitted() -> None:
    """422 keeps type, loc and msg but drops `input` and `ctx`."""
    app = FastAPI()
    register_exception_handlers(app)

    @app.post("/login")
    async def login(body: _Login) -> None:
        return None

    submitted = "a-password-long-enough-to-fail".replace("-", " ")
    response = TestClient(app).post(
        "/login",
        json={"username": "sam", "password": submitted, "x": "leak"},
    )

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["status"] == 422
    errors = body["detail"]
    assert {e["type"] for e in errors} == {"string_too_long", "extra_forbidden"}
    assert all(set(e) == {"type", "loc", "msg"} for e in errors)
    assert ["body", "password"] in [e["loc"] for e in errors]
    assert submitted not in response.text
    assert "leak" not in response.text


def test_malformed_json_does_not_echo_the_body() -> None:
    """A syntax error answers 422 without the raw body."""
    app = FastAPI()
    register_exception_handlers(app)

    @app.post("/login")
    async def login(body: _Login) -> None:
        return None

    response = TestClient(app).post(
        "/login",
        content=b'{"password": "hunter2"',
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 422
    assert "hunter2" not in response.text


def _routed_client() -> TestClient:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/api/v1/thing")
    async def thing() -> dict[str, str]:
        return {"ok": "yes"}

    @app.get("/api/v1/missing")
    async def missing() -> None:
        raise NotFoundError("Thing 1 was not found.")

    @app.get("/page")
    async def page() -> dict[str, str]:
        return {"ok": "yes"}

    return TestClient(app)


def test_unknown_api_path_is_a_problem_response() -> None:
    """A path nothing serves under /api answers like any other 404."""
    response = _routed_client().get("/api/v1/items")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "about:blank",
        "title": "NotFoundError",
        "status": 404,
        "detail": "No such API endpoint.",
        "instance": "http://testserver/api/v1/items",
    }


def test_wrong_method_is_a_problem_response_with_allow() -> None:
    """A known path with the wrong verb is a 405 problem that keeps Allow."""
    response = _routed_client().post("/api/v1/thing")

    assert response.status_code == 405
    assert response.headers["content-type"] == "application/problem+json"
    assert "GET" in response.headers["allow"]
    assert response.json() == {
        "type": "about:blank",
        "title": "MethodNotAllowedError",
        "status": 405,
        "detail": "This endpoint does not accept POST.",
        "instance": "http://testserver/api/v1/thing",
    }


def test_a_routes_own_404_is_unchanged() -> None:
    """Domain 404s keep their own detail."""
    response = _routed_client().get("/api/v1/missing")

    assert response.status_code == 404
    assert response.json()["detail"] == "Thing 1 was not found."


def test_non_api_paths_keep_the_framework_default() -> None:
    """Only /api is reshaped; elsewhere the default response stands."""
    client = _routed_client()

    not_found = client.get("/elsewhere")
    wrong_method = client.post("/page")

    assert not_found.status_code == 404
    assert not_found.json() == {"detail": "Not Found"}
    assert wrong_method.status_code == 405
    assert wrong_method.json() == {"detail": "Method Not Allowed"}


@pytest.mark.parametrize(
    "error",
    [
        InterfaceError("SELECT 1", None, Exception("connection is closed")),
        OperationalError("SELECT 1", None, Exception("server closed")),
        ConnectionRefusedError("refused"),
        socket.gaierror(-2, "Name or service not known"),
        # A request that waited for a pooled connection and gave up: the server is busy.
        PoolTimeoutError("QueuePool limit of size 5 overflow 10 reached"),
    ],
)
def test_database_outage_is_a_503_without_a_traceback(error: Exception) -> None:
    """A lost database answers 503 with Retry-After and logs one warning."""
    with capture_logs() as logs:
        response = _client(error).get("/boom")

    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["retry-after"] == "5"
    assert response.json()["title"] == "Service Unavailable"
    assert "SELECT" not in response.text
    (entry,) = [e for e in logs if e["event"] == "database unavailable"]
    assert entry["log_level"] == "warning"
    assert "exc_info" not in entry


def test_a_stale_version_maps_to_409() -> None:
    """A change based on a version that has moved on conflicts with the current one."""
    response = _client(StaleVersionError("The item changed.")).get("/boom")

    assert response.status_code == 409
    assert response.json()["detail"] == "The item changed."


def test_a_group_of_one_error_answers_as_that_error() -> None:
    """Sources asked side by side wrap what escapes in a group; its status stays."""
    nested = ExceptionGroup("outer", [ExceptionGroup("inner", [NotFoundError("Gone")])])

    response = _client(nested).get("/boom")

    assert response.status_code == 404
    assert response.json()["detail"] == "Gone"


def test_a_group_of_one_framework_error_uses_its_own_handler() -> None:
    """A member whose handler is a coroutine is awaited."""
    from starlette.exceptions import HTTPException

    response = _client(ExceptionGroup("one", [HTTPException(418)])).get("/boom")

    assert response.status_code == 418


def test_a_group_of_several_errors_is_a_logged_500() -> None:
    """Several members are a bug; each is in the log, none in the answer."""
    group = ExceptionGroup("two", [NotFoundError("Gone"), ValueError("secret")])

    with capture_logs() as logs:
        response = _client(group).get("/boom")

    assert response.status_code == 500
    assert "secret" not in response.text
    assert logs[-1]["event"] == "unhandled exception group"
    assert logs[-1]["exc_info"] is group


def test_a_note_on_an_error_never_reaches_the_answer() -> None:
    """Notes are for operators: the answer holds only the error's own fields."""
    error = NotFoundError("Gone")
    error.add_note("get /movie/603")

    response = _client(error).get("/boom")

    assert response.json()["detail"] == "Gone"
    assert "603" not in response.text
