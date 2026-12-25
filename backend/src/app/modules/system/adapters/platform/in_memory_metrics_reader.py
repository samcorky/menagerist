from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.modules.system.domain.metrics import MetricsSnapshot


class InMemoryMetricsReader:
    """Fixed-snapshot `MetricsReader` for tests - no database or storage required."""

    def __init__(self, snapshot: MetricsSnapshot) -> None:
        self._snapshot = snapshot

    async def read(self) -> MetricsSnapshot:
        """Return the snapshot this adapter was configured with."""
        return self._snapshot
