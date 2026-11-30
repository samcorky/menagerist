import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, NoReturn, cast

import time_machine
from fastapi import Depends, FastAPI
from starlette.testclient import TestClient

from app.entrypoints.api.shared.http.problem_response import register_exception_handlers
from app.entrypoints.api.shared.http.rate_limit import (
    WINDOW_SECONDS,
    RateLimitBucket,
    RequestLimiter,
    limit_for,
    rate_limited,
)
from app.platform.config.rate_limit import RateLimitSettings
from app.shared_kernel.short_lived_store import (
    InMemoryShortLivedStore,
    ShortLivedStoreError,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest

    from app.shared_kernel.short_lived_store import ShortLivedStore


NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def _limiter() -> RequestLimiter:
    return RequestLimiter(InMemoryShortLivedStore())


async def test_requests_up_to_the_limit_pass_and_the_next_waits_for_the_window() -> (
    None
):
    """The first `limit` pass; the next is told how long is left."""
    limiter = _limiter()
    with time_machine.travel(NOW, tick=False) as clock:
        for _ in range(3):
            assert await limiter.hit(RateLimitBucket.UPLOADS, "a", limit=3) is None

        clock.shift(timedelta(seconds=20))
        retry = await limiter.hit(RateLimitBucket.UPLOADS, "a", limit=3)

    assert retry == WINDOW_SECONDS - 20


async def test_waiting_out_the_window_starts_a_new_one() -> None:
    """Refused requests do not extend the window, so Retry-After always works."""
    limiter = _limiter()
    with time_machine.travel(NOW, tick=False) as clock:
        assert await limiter.hit(RateLimitBucket.SEARCH, "a", limit=1) is None
        for _ in range(5):
            assert await limiter.hit(RateLimitBucket.SEARCH, "a", limit=1) is not None

        clock.shift(timedelta(seconds=WINDOW_SECONDS))

        assert await limiter.hit(RateLimitBucket.SEARCH, "a", limit=1) is None


async def test_buckets_and_callers_are_counted_separately() -> None:
    """One caller's or group's use never spends another's."""
    limiter = _limiter()
    assert await limiter.hit(RateLimitBucket.UPLOADS, "a", limit=1) is None
    assert await limiter.hit(RateLimitBucket.UPLOADS, "b", limit=1) is None
    assert await limiter.hit(RateLimitBucket.IMPORTS, "a", limit=1) is None
    assert await limiter.hit(RateLimitBucket.UPLOADS, "a", limit=1) is not None


class _Down:
    """A store that cannot be reached."""

    async def hit(self, namespace: str, key: str, *, window: timedelta) -> NoReturn:
        raise ShortLivedStoreError


async def test_a_store_that_cannot_be_reached_still_limits_in_this_process() -> None:
    """The limit degrades to a count in this process; it is never switched off."""
    limiter = RequestLimiter(cast("ShortLivedStore", _Down()))

    assert await limiter.hit(RateLimitBucket.UPLOADS, "a", limit=2) is None
    assert await limiter.hit(RateLimitBucket.UPLOADS, "a", limit=2) is None
    refused = await limiter.hit(RateLimitBucket.UPLOADS, "a", limit=2)

    assert refused is not None
    assert 1 <= refused <= WINDOW_SECONDS


def test_every_bucket_has_a_limit_setting() -> None:
    """A new bucket without a setting fails here, not in production."""
    settings = RateLimitSettings()
    for bucket in RateLimitBucket:
        assert limit_for(settings, bucket) >= 0


def _app(bucket: RateLimitBucket) -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

    @app.post("/work", dependencies=[Depends(rate_limited(bucket))])
    async def work() -> dict[str, bool]:
        return {"ok": True}

    return app


def test_a_route_over_its_limit_answers_429_with_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The global handler turns the refusal into a problem+json with Retry-After."""
    monkeypatch.setenv("MENAGERIST_RATE_LIMIT_UPLOADS_PER_MINUTE", "2")
    client = TestClient(_app(RateLimitBucket.UPLOADS))

    assert client.post("/work").status_code == 200
    assert client.post("/work").status_code == 200
    refused = client.post("/work")

    assert refused.status_code == 429
    assert refused.headers["content-type"].startswith("application/problem+json")
    assert 1 <= int(refused.headers["Retry-After"]) <= WINDOW_SECONDS


def test_zero_turns_the_limit_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """A limit of 0 never refuses."""
    monkeypatch.setenv("MENAGERIST_RATE_LIMIT_THUMBNAILS_PER_MINUTE", "0")
    client = TestClient(_app(RateLimitBucket.THUMBNAILS))

    assert all(client.post("/work").status_code == 200 for _ in range(50))


def test_each_user_has_their_own_allowance(
    monkeypatch: pytest.MonkeyPatch, as_user: Callable[..., None]
) -> None:
    """A second user is not refused because the first used up theirs."""
    monkeypatch.setenv("MENAGERIST_RATE_LIMIT_IMPORTS_PER_MINUTE", "1")
    app = _app(RateLimitBucket.IMPORTS)
    client = TestClient(app)
    assert client.post("/work").status_code == 200
    assert client.post("/work").status_code == 429

    as_user(app, uuid.uuid7())
    assert client.post("/work").status_code == 200
