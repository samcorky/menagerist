from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.views.ports.unit_of_work import ViewsUnitOfWork
from app.shared_kernel.access import Access, System
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    import uuid

    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()

DEFAULT_BATCH_SIZE = 100


@dataclass(kw_only=True)
class PurgeExpiredViewsCommand:
    """Request to hard-delete views that were deleted before `older_than`."""

    older_than: datetime
    dry_run: bool = False
    batch_size: int = DEFAULT_BATCH_SIZE

    def __post_init__(self) -> None:
        """Refuse a naive cutoff or a batch that could never make progress."""
        if self.older_than.tzinfo is None:
            raise ValidationError("older_than must be timezone-aware")
        if self.batch_size < 1:
            raise ValidationError("batch_size must be at least 1")


@dataclass(frozen=True, kw_only=True)
class PurgeExpiredViewsResult:
    """How many views were (or, for a dry run, would be) hard-deleted."""

    views: int


class PurgeExpiredViews(
    CommandHandler[
        ViewsUnitOfWork,
        PurgeExpiredViewsCommand,
        PurgeExpiredViewsResult,
    ]
):
    """Hard-delete every owner's views deleted before the cutoff.

    Live views are never touched, and one restored since it was listed is skipped.
    """

    access: ClassVar[Access] = System()

    async def _handle(
        self, command: PurgeExpiredViewsCommand, actor: Actor
    ) -> PurgeExpiredViewsResult:
        """Count (dry run) or purge expired views in bounded batches."""
        if command.dry_run:
            async with self._uow as repos:
                return PurgeExpiredViewsResult(
                    views=await repos.views.count_deleted_before(command.older_than)
                )
        purged = 0
        while True:
            async with self._uow as repos:
                batch = await repos.views.list_deleted_before(
                    command.older_than, limit=command.batch_size
                )
            if not batch:
                break
            for view in batch:
                if await self._purge_one(view.id, command.older_than):
                    purged += 1
        logger.info("expired views purged", views=purged)
        return PurgeExpiredViewsResult(views=purged)

    async def _purge_one(self, view_id: uuid.UUID, cutoff: datetime) -> bool:
        """Purge one view if it is still deleted before the cutoff."""
        async with self._uow as repos:
            view = await repos.views.get_deleted(
                view_id, scope=ContentFilter.everyone()
            )
            if view is None or not (view.deleted_at and view.deleted_at < cutoff):
                return False
            await repos.views.purge(view.id)
            await self._uow.commit()
        return True
