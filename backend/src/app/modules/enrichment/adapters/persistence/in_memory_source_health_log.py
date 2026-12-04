from datetime import UTC, datetime

from app.modules.enrichment.domain.source_health import SourceFailure, SourceHealth


class InMemorySourceHealthLog:
    """`SourceHealthLog` held in a dict, for tests and a single process."""

    def __init__(self) -> None:
        """Start with nothing recorded."""
        self.records: dict[str, SourceHealth] = {}

    async def succeeded(self, provider_key: str) -> None:
        """Record a call that worked."""
        self.records[provider_key] = (await self.read(provider_key)).succeeded(
            datetime.now(UTC)
        )

    async def failed(self, provider_key: str, failure: SourceFailure) -> None:
        """Record a call that failed."""
        self.records[provider_key] = (await self.read(provider_key)).failed(
            failure, datetime.now(UTC)
        )

    async def paused(self, provider_key: str, until: datetime) -> None:
        """Record a pause."""
        self.records[provider_key] = (await self.read(provider_key)).paused(until)

    async def read(self, provider_key: str) -> SourceHealth:
        """Return the record, or an empty one."""
        return self.records.get(provider_key, SourceHealth())
