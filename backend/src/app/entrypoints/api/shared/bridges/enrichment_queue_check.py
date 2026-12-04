"""Bridge the enrichment queue's state into the Status page.

One line on the admin detail view, of counts alone: whose runs they are and what is in
them are never part of it. It warns when a waiting run has stopped moving or one could
not finish lately, and is left out on a server with no source on and nothing queued.
"""

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

import structlog

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.enrichment.adapters.api.dependencies import (
    get_provider_registry,
    get_provider_settings,
)
from app.modules.enrichment.adapters.persistence.enrichment_run_repository import (
    SqlAlchemyEnrichmentRunRepository,
)
from app.modules.enrichment.application.assess_enrichment_queue import (
    AssessEnrichmentQueue,
    AssessEnrichmentQueueQuery,
    QueueHealth,
)
from app.modules.system.domain.readiness import CheckObservation, CheckStatus
from app.platform.database import get_session_factory
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine
    from typing import Any

logger = structlog.get_logger(__name__)

QUEUE_KEY: Final = "scheduler:enrichmentQueue"
UNIT: Final = "runs"


async def _assess() -> QueueHealth:
    async with get_session_factory()() as session:
        use_case = AssessEnrichmentQueue(
            SqlAlchemyEnrichmentRunRepository(session), get_access_guard()
        )
        return await use_case.handle(AssessEnrichmentQueueQuery(), SYSTEM_ACTOR)


async def _any_source_on() -> bool:
    return bool(await get_provider_registry().enabled(get_provider_settings()))


def _runs(count: int) -> str:
    return "1 run" if count == 1 else f"{count} runs"


def _trouble(health: QueueHealth) -> str:
    sentences = []
    if health.stalled:
        verb = "has" if health.stalled == 1 else "have"
        sentences.append(
            f"{_runs(health.stalled)} {verb} not moved for over an hour. "
            + "Check that the worker is running."
        )
    if health.failed_recently:
        sentences.append(
            f"{_runs(health.failed_recently)} could not finish in the last day."
        )
    return " ".join(sentences)


class EnrichmentQueueCheck:
    """One informational line for the queue; it never fails readiness."""

    def __init__(
        self,
        assess: Callable[[], Coroutine[Any, Any, QueueHealth]] = _assess,
        sources_on: Callable[[], Coroutine[Any, Any, bool]] = _any_source_on,
    ) -> None:
        """Read the queue through `assess` (tests pass their own)."""
        self._assess = assess
        self._sources_on = sources_on

    async def run(self) -> dict[str, CheckObservation]:
        """Report the runs waiting; a check that cannot run only warns."""
        try:
            health = await self._assess()
            if health == QueueHealth() and not await self._sources_on():
                return {}
        except Exception:
            logger.exception("enrichment queue check failed")
            return {
                QUEUE_KEY: _row(
                    "unknown", CheckStatus.WARN, "The queue could not be checked."
                )
            }
        trouble = _trouble(health)
        status = CheckStatus.WARN if trouble else CheckStatus.PASS
        return {QUEUE_KEY: _row(health.waiting, status, trouble or None)}


def _row(value: int | str, status: CheckStatus, output: str | None) -> CheckObservation:
    return CheckObservation(
        component_type="component",
        observed_value=value,
        observed_unit=UNIT,
        status=status,
        time=datetime.now(UTC),
        output=output,
    )
