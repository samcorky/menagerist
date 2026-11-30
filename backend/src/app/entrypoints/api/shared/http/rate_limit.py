"""Per-user request limits for the endpoints that are expensive to serve.

A route declares `dependencies=[Depends(rate_limited(RateLimitBucket.UPLOADS))]`.
The counts live in the shared short-lived store, so the limit holds across workers;
it protects the server's resources, not accounts (credential guessing is throttled in
the identity module). If the store cannot be reached the count falls back to this
process, so a limit still applies (per worker) and a failing store never switches the
limiter off. The check runs after authentication, so a request that is not signed
in is a 401 and never uses a user's allowance.
"""

import math
from datetime import timedelta
from enum import StrEnum
from functools import lru_cache
from typing import TYPE_CHECKING, Annotated, Any

import structlog
from fastapi import Depends

from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.http.problem_response import error_response
from app.platform.config.rate_limit import RateLimitSettings, get_rate_limit_settings
from app.platform.short_lived_store import get_short_lived_store
from app.shared_kernel.actor import Actor  # noqa: TC001
from app.shared_kernel.errors import TooManyRequestsError
from app.shared_kernel.short_lived_store import (
    InMemoryShortLivedStore,
    ShortLivedStoreError,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.shared_kernel.short_lived_store import ShortLivedStore

logger = structlog.get_logger()

WINDOW_SECONDS = 60
WINDOW = timedelta(seconds=WINDOW_SECONDS)


class RateLimitBucket(StrEnum):
    """A group of routes that share one allowance."""

    UPLOADS = "uploads"
    THUMBNAILS = "thumbnails"
    SEARCH = "search"
    IMPORTS = "imports"


class RateLimitedError(TooManyRequestsError):
    """Raised when a caller has used a route group's allowance for now."""


def limit_for(settings: RateLimitSettings, bucket: RateLimitBucket) -> int:
    """Return how many requests `bucket` allows per window; `0` means no limit.

    The `match` has no default, so mypy reports a missing return for a bucket
    that has no setting.
    """
    match bucket:
        case RateLimitBucket.UPLOADS:
            return settings.uploads_per_minute
        case RateLimitBucket.THUMBNAILS:
            return settings.thumbnails_per_minute
        case RateLimitBucket.SEARCH:
            return settings.search_per_minute
        case RateLimitBucket.IMPORTS:
            return settings.imports_per_minute


class RequestLimiter:
    """Fixed-window request counts, per bucket and caller, kept in the shared store."""

    def __init__(self, store: ShortLivedStore) -> None:
        self._store = store
        self._fallback = InMemoryShortLivedStore()

    async def hit(
        self, bucket: RateLimitBucket, caller: str, *, limit: int
    ) -> int | None:
        """Count one request; return seconds to wait if it is over `limit`, else `None`.

        A refused request is counted too, but the window is fixed at its first request,
        so waiting out `Retry-After` always works.
        """
        namespace = f"rate_limit:{bucket.value}"
        try:
            window = await self._store.hit(namespace, caller, window=WINDOW)
        except ShortLivedStoreError:
            logger.warning("rate limit store unavailable; counting in this process")
            window = await self._fallback.hit(namespace, caller, window=WINDOW)
        if window.count <= limit:
            return None
        return max(1, math.ceil(window.resets_in.total_seconds()))


@lru_cache(maxsize=1)
def get_rate_limiter() -> RequestLimiter:
    """Return the process-wide limiter."""
    return RequestLimiter(get_short_lived_store())


def rate_limited(bucket: RateLimitBucket) -> Callable[..., Awaitable[None]]:
    """Build a route dependency that enforces `bucket`'s allowance on the caller."""

    async def enforce(
        actor: Annotated[Actor, Depends(get_current_actor)],
        counter: Annotated[RequestLimiter, Depends(get_rate_limiter)],
        settings: Annotated[RateLimitSettings, Depends(get_rate_limit_settings)],
    ) -> None:
        limit = limit_for(settings, bucket)
        if limit == 0:
            return
        retry_after = await counter.hit(bucket, str(actor.id), limit=limit)
        if retry_after is not None:
            logger.warning("rate_limited", bucket=bucket, user_id=str(actor.id))
            raise RateLimitedError(
                "Too many requests. Try again later.", retry_after=retry_after
            )

    return enforce


def _rate_limited_response() -> dict[int | str, dict[str, Any]]:
    responses = error_response(
        RateLimitedError,
        detail="Too many requests. Try again later.",
        description="Too many requests recently; wait for `Retry-After` seconds.",
    )
    responses[429]["headers"] = {
        "Retry-After": {
            "description": "Seconds to wait before trying again.",
            "schema": {"type": "integer"},
        }
    }
    return responses


RATE_LIMITED_RESPONSE = _rate_limited_response()
