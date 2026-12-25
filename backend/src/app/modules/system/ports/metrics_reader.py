from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from app.modules.system.domain.metrics import MetricsSnapshot


class MetricsReader(Protocol):
    """Reads the instance-wide numbers a metrics scrape reports."""

    async def read(self) -> MetricsSnapshot:
        """Return the current counts and sizes."""
        ...
