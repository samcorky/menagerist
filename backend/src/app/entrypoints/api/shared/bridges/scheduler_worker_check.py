"""Bridge scheduler liveness into warn-only system readiness diagnostics."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import structlog

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.scheduling.adapters.persistence.job_run_reader import (
    SqlAlchemyJobRunReader,
)
from app.modules.scheduling.application.get_worker_status import (
    GetWorkerStatus,
    GetWorkerStatusQuery,
)
from app.modules.system.domain.readiness import CheckObservation, CheckStatus
from app.platform.config.scheduler import get_scheduler_settings
from app.platform.database import DATABASE_OUTAGE_ERRORS
from app.platform.units import duration_of
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = structlog.get_logger(__name__)


class SchedulerWorkerCheck:
    """Warn after the configured heartbeat timeout, including on check failure."""

    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory
        self._timeout = duration_of(get_scheduler_settings().worker_heartbeat_timeout)

    async def run(self) -> dict[str, CheckObservation]:
        """Query through the scheduling application boundary in a short session."""
        now = datetime.now(UTC)
        try:
            async with self._factory() as session:
                alive = await GetWorkerStatus(
                    SqlAlchemyJobRunReader(session), get_access_guard()
                ).handle(
                    GetWorkerStatusQuery(since=now - self._timeout),
                    SYSTEM_ACTOR,
                )
            waited = int(self._timeout.total_seconds())
            output = (
                None if alive else f"No worker heartbeat in the last {waited} seconds."
            )
            observed_value = "running" if alive else "stale"
        except Exception as error:
            if isinstance(error, DATABASE_OUTAGE_ERRORS):
                logger.warning(
                    "worker readiness check failed", error=type(error).__name__
                )
            else:
                logger.exception("worker readiness check failed")
            alive = False
            observed_value = "unknown"
            output = "Worker status could not be checked."
        return {
            "scheduler:workerHeartbeat": CheckObservation(
                component_type="component",
                observed_value=observed_value,
                observed_unit="state",
                status=CheckStatus.PASS if alive else CheckStatus.WARN,
                time=now,
                output=output,
            )
        }
