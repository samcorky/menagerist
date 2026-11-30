"""How the enrichment module's errors answer over HTTP, once a route raises them."""

from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from app.entrypoints.api.shared.http.problem_response import register_exception_handlers
from app.modules.enrichment.domain.errors import (
    ProviderDisabledError,
    ProviderUnavailableError,
    UnknownProviderError,
    UnknownRecordKindError,
)

if TYPE_CHECKING:
    from app.shared_kernel.errors import DomainError, InfrastructureError


def _client(error: DomainError | InfrastructureError) -> TestClient:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/boom")
    async def boom() -> None:
        raise error

    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (ProviderUnavailableError("Open Library could not be reached."), 503),
        (UnknownProviderError("There is no enrichment source called 'x'."), 404),
        (ProviderDisabledError("The enrichment source 'x' is not turned on."), 409),
        (UnknownRecordKindError("Open Library does not search 'movie'."), 400),
    ],
)
def test_each_error_has_the_status_a_caller_can_act_on(
    error: DomainError | InfrastructureError, status: int
) -> None:
    """A source being down is retryable (503); the rest say what to change."""
    response = _client(error).get("/boom")

    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["detail"] == str(error)
