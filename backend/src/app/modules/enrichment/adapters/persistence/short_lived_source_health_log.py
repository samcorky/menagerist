"""Source health kept in the shared short-lived store, next to the throttle rows.

One small entry per source: the times of the last success and failure, the kind of
the last failure and how many have failed in a row. A pause the source asked for is
an entry of its own that expires when the pause is up, so recording a call cannot
lift it. It holds no query, title or
number that was looked up. Read, change and write is not atomic, so two calls ending
together can lose one count; the streak only decides when to warn, so that is fine.
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

import structlog

from app.modules.enrichment.domain.source_health import SourceFailure, SourceHealth
from app.shared_kernel.short_lived_store import JsonValue, ShortLivedStoreError

if TYPE_CHECKING:
    from app.shared_kernel.short_lived_store import ShortLivedStore

logger = structlog.get_logger()

NAMESPACE: Final = "enrichment_health"
PAUSE_NAMESPACE: Final = "enrichment_pause"
# Long enough to show a source nobody has used for a while; it is refreshed by use.
KEEP_FOR: Final = timedelta(days=30)


class ShortLivedSourceHealthLog:
    """`SourceHealthLog` over a `ShortLivedStore`."""

    def __init__(self, store: ShortLivedStore) -> None:
        """Keep outcomes in `store`."""
        self._store = store

    async def succeeded(self, provider_key: str) -> None:
        """Record a call that worked."""
        health = await self.read(provider_key)
        await self._write(provider_key, health.succeeded(datetime.now(UTC)))

    async def failed(self, provider_key: str, failure: SourceFailure) -> None:
        """Record a call that failed."""
        health = await self.read(provider_key)
        await self._write(provider_key, health.failed(failure, datetime.now(UTC)))

    async def paused(self, provider_key: str, until: datetime) -> None:
        """Record a pause, unless a longer one already stands."""
        health = (await self.read(provider_key)).paused(until)
        left = health.pause_left(datetime.now(UTC))
        if left is None:
            return
        try:
            await self._store.put(
                PAUSE_NAMESPACE, provider_key, _time(health.paused_until), ttl=left
            )
        except ShortLivedStoreError:
            logger.warning("source pause not recorded", provider=provider_key)

    async def read(self, provider_key: str) -> SourceHealth:
        """Return the record; an unreadable store or entry reads as empty."""
        try:
            value = await self._store.get(NAMESPACE, provider_key)
            pause = await self._store.get(PAUSE_NAMESPACE, provider_key)
        except ShortLivedStoreError:
            logger.warning("source health unavailable", provider=provider_key)
            return SourceHealth()
        return replace(_from_json(value), paused_until=_parse(pause))

    async def _write(self, provider_key: str, health: SourceHealth) -> None:
        try:
            await self._store.put(
                NAMESPACE, provider_key, _to_json(health), ttl=KEEP_FOR
            )
        except ShortLivedStoreError:
            logger.warning("source health not recorded", provider=provider_key)


def _to_json(health: SourceHealth) -> JsonValue:
    return {
        "last_success_at": _time(health.last_success_at),
        "last_failure_at": _time(health.last_failure_at),
        "last_failure": health.last_failure.value if health.last_failure else None,
        "failure_streak": health.failure_streak,
    }


def _time(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _from_json(value: JsonValue) -> SourceHealth:
    if not isinstance(value, dict):
        return SourceHealth()
    streak = value.get("failure_streak")
    failure = value.get("last_failure")
    return SourceHealth(
        last_success_at=_parse(value.get("last_success_at")),
        last_failure_at=_parse(value.get("last_failure_at")),
        last_failure=(
            SourceFailure(failure)
            if isinstance(failure, str) and failure in set(SourceFailure)
            else None
        ),
        failure_streak=streak if isinstance(streak, int) and streak > 0 else 0,
    )


def _parse(value: JsonValue) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None
