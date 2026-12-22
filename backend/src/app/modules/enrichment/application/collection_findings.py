"""Scanning a person's collection, and reading and setting aside what it finds."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, ClassVar, Final

from app.modules.enrichment.application.enrichment_runs import ENRICHMENT_QUEUE_JOB
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.domain.collection_finding import CollectionFinding
from app.modules.enrichment.domain.enrichment_run import (
    MAX_RUN_ITEMS,
    EnrichmentRun,
    RunKind,
)
from app.modules.enrichment.domain.errors import FindingNotFoundError

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.unit_of_work import (
    EnrichmentRepos,
    EnrichmentUnitOfWork,
)
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler, QueryHandler
from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.job_queue import JobQueue

_READ: Final = Content(EnrichmentPermission.SOURCE_READ)
_WRITE: Final = Content(EnrichmentPermission.SOURCE_WRITE)


@dataclass(kw_only=True)
class StartCollectionScanCommand:
    """Request to scan the person's matched items for gaps."""


@dataclass(kw_only=True)
class ListCollectionFindingsQuery:
    """Request for the findings set aside, or those not."""

    dismissed: bool = False


@dataclass(kw_only=True)
class CollectionFindingCommand:
    """Request naming one finding."""

    finding_id: uuid.UUID


class StartCollectionScan(
    CommandHandler[EnrichmentUnitOfWork, StartCollectionScanCommand, EnrichmentRun]
):
    """Queue a scan over every item the person has matched, and ask for the job.

    A scan only reads: it keeps findings and changes no item, so starting it needs no
    confirmation beyond the request. It covers the person's oldest matched items first,
    as many as one run takes.
    """

    access: ClassVar[Access] = _WRITE

    def __init__(
        self, uow: EnrichmentUnitOfWork, guard: AccessGuard, jobs: JobQueue
    ) -> None:
        super().__init__(uow, guard)
        self._jobs = jobs

    async def _handle(
        self, command: StartCollectionScanCommand, actor: Actor
    ) -> EnrichmentRun:
        """Store the run over the matched items, then ask for the job."""
        async with self._uow as repos:
            linked = await repos.links.list_linked_items(scope=self.scope(actor))
            if not linked:
                raise ValidationError("Match some items to a source first.")
            run = EnrichmentRun.create(
                actor.id,
                RunKind.SCAN,
                [item for _, item in linked[:MAX_RUN_ITEMS]],
                grants=actor.grants,
            )
            await repos.runs.add(run)
            await self._uow.commit()
        await self._jobs.request(ENRICHMENT_QUEUE_JOB, requested_by=actor.id)
        return run


class ListCollectionFindings(
    QueryHandler[EnrichmentRepos, ListCollectionFindingsQuery, list[CollectionFinding]]
):
    """List what scans found, the biggest gaps first, set aside or not."""

    access: ClassVar[Access] = _READ

    async def _handle(
        self, query: ListCollectionFindingsQuery, actor: Actor
    ) -> list[CollectionFinding]:
        """Return the person's findings."""
        return await self._repos.findings.list_all(
            dismissed=query.dismissed, scope=self.scope(actor)
        )


async def _owned_finding(
    repos: EnrichmentRepos, finding_id: uuid.UUID, scope: ContentFilter
) -> CollectionFinding:
    finding = await repos.findings.get(finding_id, scope=scope)
    if finding is None:
        msg = f"Finding {finding_id} not found."
        raise FindingNotFoundError(msg)
    return finding


class DismissCollectionFinding(
    CommandHandler[EnrichmentUnitOfWork, CollectionFindingCommand, CollectionFinding]
):
    """Set a finding aside; a later scan refreshes it but does not bring it back."""

    access: ClassVar[Access] = _WRITE

    async def _handle(
        self, command: CollectionFindingCommand, actor: Actor
    ) -> CollectionFinding:
        """Mark it dismissed."""
        async with self._uow as repos:
            finding = await _owned_finding(repos, command.finding_id, self.scope(actor))
            finding.dismiss(datetime.now(UTC))
            await repos.findings.save(finding)
            await self._uow.commit()
        return finding


class RestoreCollectionFinding(
    CommandHandler[EnrichmentUnitOfWork, CollectionFindingCommand, CollectionFinding]
):
    """Bring a dismissed finding back."""

    access: ClassVar[Access] = _WRITE

    async def _handle(
        self, command: CollectionFindingCommand, actor: Actor
    ) -> CollectionFinding:
        """Clear the dismissal."""
        async with self._uow as repos:
            finding = await _owned_finding(repos, command.finding_id, self.scope(actor))
            finding.restore()
            await repos.findings.save(finding)
            await self._uow.commit()
        return finding
