from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.system.application.permissions import SystemPermission
from app.modules.system.domain.metrics import MetricsDisabledError, MetricsSnapshot
from app.modules.system.ports.app_info_port import AppInfoPort
from app.modules.system.ports.metrics_reader import MetricsReader
from app.shared_kernel.access import Access, Requires
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class MetricsSources:
    """What a scrape reads, and whether the deployment lets anyone read it."""

    reader: MetricsReader
    app_info: AppInfoPort
    enabled: bool


@dataclass(kw_only=True, frozen=True)
class GetMetricsQuery:
    """Request for the instance's metrics."""


@dataclass(kw_only=True, frozen=True)
class Metrics:
    """The installed version and the numbers read from the instance."""

    version: str
    snapshot: MetricsSnapshot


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
        return Metrics(
            version=app_info.version, snapshot=await self._repos.reader.read()
        )
