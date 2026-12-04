"""Bridge each enrichment source's recent outcomes into the Status page.

One line per source that is turned on, on the admin detail view only. It reads what
real lookups recorded and never calls a source. A source that is off is neither
healthy nor unhealthy, so it has no line, and with none on the group is not shown. One
that is on warns after several failures in a row, or at once when it needs a key and
has none. No query, title or key appears in any line.
"""

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

import structlog

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.enrichment.adapters.api.dependencies import (
    get_provider_registry,
    get_provider_settings,
    get_source_health_log,
)
from app.modules.enrichment.application.assess_source_health import (
    AssessSourceHealth,
    AssessSourceHealthQuery,
    SourceStatus,
)
from app.modules.enrichment.domain.source_health import SourceFailure
from app.modules.system.domain.readiness import CheckObservation, CheckStatus
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine
    from typing import Any

logger = structlog.get_logger(__name__)

UNIT: Final = "source"
CHECK_FAILED_KEY: Final = "sources:enrichmentSources"

_WHY: Final = {
    SourceFailure.UNREACHABLE: "it could not be reached",
    SourceFailure.TIMEOUT: "it took too long to answer",
    SourceFailure.RATE_LIMITED: "it asked Menagerist to slow down",
    SourceFailure.UNREADABLE: "its reply could not be read",
    SourceFailure.KEY_MISSING: "no API key is set",
    SourceFailure.KEY_REJECTED: "it did not accept the API key",
}


def source_key(provider_key: str) -> str:
    """`open_library` -> `sources:openLibrary`, the key the Status page labels."""
    first, *rest = provider_key.split("_")
    return "sources:" + first + "".join(part.capitalize() for part in rest)


def _row(
    value: str,
    at: datetime,
    *,
    status: CheckStatus = CheckStatus.PASS,
    output: str | None = None,
) -> CheckObservation:
    return CheckObservation(
        component_type="component",
        observed_value=value,
        observed_unit=UNIT,
        status=status,
        time=at,
        output=output,
    )


def _when(at: datetime | None) -> str:
    return at.strftime("%Y-%m-%d %H:%M UTC") if at else "not since it was recorded"


def observe(source: SourceStatus, now: datetime) -> CheckObservation:
    """A source that is on: short of a key, unused, answering or failing."""
    if source.key_missing:
        return _row(
            "no-key",
            now,
            status=CheckStatus.WARN,
            output=" ".join(
                [
                    f"{source.label} is turned on, but no API key is set on",
                    "this server, so every lookup fails.",
                ]
            ),
        )
    health = source.health
    if health.pause_left(now):
        return _row(
            "paused",
            health.last_call_at or now,
            status=CheckStatus.WARN,
            output=" ".join(
                [
                    f"{source.label} asked Menagerist to wait.",
                    f"No lookups are sent until {_when(health.paused_until)}.",
                ]
            ),
        )
    if health.last_call_at is None:
        return _row("on", now)
    if health.failure_streak == 0 or health.last_failure is None:
        return _row("answering", health.last_call_at)
    if not health.is_failing:
        return _row(health.last_failure.value, health.last_call_at)
    return _row(
        health.last_failure.value,
        health.last_call_at,
        status=CheckStatus.WARN,
        output=" ".join(
            [
                f"The last {health.failure_streak} lookups at {source.label}",
                f"failed: {_WHY[health.last_failure]}.",
                f"It last answered {_when(health.last_success_at)}.",
            ]
        ),
    )


async def _assess() -> list[SourceStatus]:
    return await AssessSourceHealth(
        get_access_guard(),
        get_provider_registry(),
        get_provider_settings(),
        get_source_health_log(),
    ).handle(AssessSourceHealthQuery(), SYSTEM_ACTOR)


class EnrichmentSourcesCheck:
    """One informational line per enrichment source; it never fails readiness."""

    def __init__(
        self,
        assess: Callable[[], Coroutine[Any, Any, list[SourceStatus]]] = _assess,
    ) -> None:
        """Read the sources through `assess` (tests pass their own)."""
        self._assess = assess

    async def run(self) -> dict[str, CheckObservation]:
        """Report each source that is on; a check that cannot run only warns."""
        now = datetime.now(UTC)
        try:
            sources = await self._assess()
        except Exception:
            logger.exception("enrichment sources check failed")
            return {
                CHECK_FAILED_KEY: _row(
                    "unknown",
                    now,
                    status=CheckStatus.WARN,
                    output="The enrichment sources could not be checked.",
                )
            }
        return {source_key(s.key): observe(s, now) for s in sources if s.enabled}
