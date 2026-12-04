from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from datetime import datetime

    from app.modules.enrichment.domain.source_health import SourceFailure, SourceHealth


class SourceHealthLog(Protocol):
    """The latest outcome of the calls made to each source.

    Recording never fails a lookup: an outcome that cannot be kept is dropped, since
    an empty log only means "no recent calls".
    """

    async def succeeded(self, provider_key: str) -> None:
        """Record that a call to the source worked just now."""
        ...

    async def failed(self, provider_key: str, failure: SourceFailure) -> None:
        """Record that a call to the source failed just now, and why."""
        ...

    async def paused(self, provider_key: str, until: datetime) -> None:
        """Record that the source asked to be sent nothing before `until`."""
        ...

    async def read(self, provider_key: str) -> SourceHealth:
        """Return what is known of the source's recent calls."""
        ...
