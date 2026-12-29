from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, ClassVar

from app.modules.system.application.permissions import SystemPermission
from app.modules.system.domain.metrics import (
    PROCESS_COUNTS_FRESH_FOR,
    RETIRED_PROCESS,
    MetricsDisabledError,
    MetricsSnapshot,
    ProcessSample,
    add_up,
)
from app.modules.system.ports.app_info_port import AppInfoPort
from app.modules.system.ports.metrics_reader import MetricsReader
from app.modules.system.ports.process_metrics_store import ProcessMetricsStore
from app.shared_kernel.access import Access, Requires
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class MetricsSources:
    """What a scrape reads, and whether the deployment lets anyone read it."""

    reader: MetricsReader
    app_info: AppInfoPort
    process_metrics: ProcessMetricsStore
    enabled: bool


@dataclass(kw_only=True, frozen=True)
class GetMetricsQuery:
    """Request for the instance's metrics."""


@dataclass(kw_only=True, frozen=True)
class Metrics:
    """The installed version, the numbers read from the instance and the counts."""

    version: str
    snapshot: MetricsSnapshot
    # What every web and scheduler process has counted, added together.
    counted: tuple[ProcessSample, ...] = ()


class GetMetrics(QueryHandler[MetricsSources, GetMetricsQuery, Metrics]):
    """Read the numbers a monitoring system scrapes, for administrators.

    The permission is checked first, so a caller without it learns nothing about
    whether the deployment has metrics on.
    """

    access: ClassVar[Access] = Requires(SystemPermission.READ_METRICS)

    async def _handle(self, query: GetMetricsQuery, actor: Actor) -> Metrics:
        """Return the version and a fresh snapshot, or refuse when metrics are off."""
        if not self._repos.enabled:
            raise MetricsDisabledError
        app_info = await self._repos.app_info.load()
        since = datetime.now(UTC) - PROCESS_COUNTS_FRESH_FOR
        return Metrics(
            version=app_info.version,
            snapshot=await self._repos.reader.read(),
            counted=add_up(
                await self._repos.process_metrics.written_since(
                    since, also=RETIRED_PROCESS
                )
            ),
        )
