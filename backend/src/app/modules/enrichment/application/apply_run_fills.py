"""Applying what a fill run found, a batch of items at a time."""

import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.application.apply_all_sources import (
    ApplyAllSources,
    ApplyAllSourcesCommand,
)
from app.modules.enrichment.application.enrichment_runs import owned_run
from app.modules.enrichment.application.fill_plan import default_values
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.review_all_sources import (
    ReviewAllSources,
    ReviewAllSourcesQuery,
)
from app.modules.enrichment.domain.enrichment_run import EnrichmentRun, RunKind
from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import DomainError, ValidationError
from app.shared_kernel.progress import failure_reason

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class ApplyRunFillsCommand:
    """Request to write what a fill run found into some of its items.

    With no `item_ids`, every item still waiting is done.
    """

    run_id: uuid.UUID
    item_ids: tuple[uuid.UUID, ...] | None = None


@dataclass(frozen=True, kw_only=True)
class ApplyRunFillsResult:
    """The run after the apply, and what became of each item asked for.

    `failed` pairs an item with why nothing was written to it: it stays on the list,
    so it can be tried again or reviewed by hand.
    """

    run: EnrichmentRun
    filled: int
    failed: list[tuple[uuid.UUID, str]] = field(default_factory=list)


class ApplyRunFills(
    CommandHandler[EnrichmentUnitOfWork, ApplyRunFillsCommand, ApplyRunFillsResult]
):
    """Write the default choices of each item's review, as ticking it all would.

    Each item is reviewed and applied by the same use cases a person's review uses, so
    the fields are those the review ticks, read afresh from the sources, and each
    write is checked against the item's version. One item that cannot be written is
    reported and does not stop the rest. Each write has its own undo, as a review's.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_WRITE)

    def __init__(
        self,
        uow: EnrichmentUnitOfWork,
        guard: AccessGuard,
        review: ReviewAllSources,
        apply: ApplyAllSources,
    ) -> None:
        super().__init__(uow, guard)
        self._review = review
        self._apply = apply

    async def _handle(
        self, command: ApplyRunFillsCommand, actor: Actor
    ) -> ApplyRunFillsResult:
        """Apply item by item, then note what was written on the run."""
        async with self._uow as repos:
            run = await owned_run(repos, command.run_id, self.scope(actor))
        if run.kind is not RunKind.FILL:
            raise ValidationError("Only a fill run has fields to write.")
        asked = None if command.item_ids is None else set(command.item_ids)
        waiting = [
            result.item_id
            for result in run.results
            if result.waiting_to_fill and (asked is None or result.item_id in asked)
        ]
        written: dict[uuid.UUID, tuple[str, ...]] = {}
        failed: list[tuple[uuid.UUID, str]] = []
        for item_id in waiting:
            try:
                written[item_id] = await self._fill(item_id, command.run_id, actor)
            except DomainError as error:
                logger.info(
                    "run fill skipped", item_id=item_id, error=type(error).__name__
                )
                failed.append((item_id, failure_reason(error)))
        async with self._uow as repos:
            run = await owned_run(repos, command.run_id, self.scope(actor))
            for item_id, fields in written.items():
                run.mark_written(item_id, fields)
            await repos.runs.save(run)
            await self._uow.commit()
        return ApplyRunFillsResult(
            run=run, filled=sum(bool(f) for f in written.values()), failed=failed
        )

    async def _fill(
        self, item_id: uuid.UUID, run_id: uuid.UUID, actor: Actor
    ) -> tuple[str, ...]:
        """Review the item and write its default choices; none to write is fine."""
        review = await self._review.handle(
            ReviewAllSourcesQuery(item_id=item_id), actor
        )
        values = default_values(review.rows)
        if not values:
            return ()
        applied = await self._apply.handle(
            ApplyAllSourcesCommand(
                item_id=item_id,
                version=review.version,
                fields=values,
                run_id=run_id,
            ),
            actor,
        )
        return tuple(applied.applied)
