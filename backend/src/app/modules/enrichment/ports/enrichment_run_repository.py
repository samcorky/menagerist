"""Where runs in the enrichment queue are kept."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    from app.modules.enrichment.domain.enrichment_run import EnrichmentRun
    from app.shared_kernel.content_filter import ContentFilter


class EnrichmentRunRepository(Protocol):
    """Runs, each read within the caller's scope."""

    async def add(self, run: EnrichmentRun) -> None:
        """Keep a new run."""
        ...

    async def get(
        self, run_id: uuid.UUID, *, scope: ContentFilter, for_update: bool = False
    ) -> EnrichmentRun | None:
        """Return the run, or `None` if unknown or outside `scope`.

        `for_update` holds it until the transaction ends, so the worker and the
        person cannot overwrite each other.
        """
        ...

    async def save(self, run: EnrichmentRun) -> None:
        """Store a changed run."""
        ...

    async def list_for_owner(self, *, scope: ContentFilter) -> list[EnrichmentRun]:
        """Return the runs within `scope`, newest first."""
        ...

    async def count_failed_since(self, since: datetime) -> int:
        """How many runs, anyone's, failed at or after `since`; for the Status page."""
        ...

    async def list_waiting(self) -> list[EnrichmentRun]:
        """Every queued or running run, the longest untouched first.

        For the worker alone: it is not scoped to a person.
        """
        ...
