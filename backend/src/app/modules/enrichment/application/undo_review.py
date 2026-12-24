import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.record_link_history import record_link
from app.modules.enrichment.application.undo_store import forget, recall
from app.modules.enrichment.domain import link_history
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import ItemNotFoundError, UndoUnavailableError
from app.modules.enrichment.domain.link_history import Origin

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_fields import ItemFields  # noqa: TC001
from app.modules.enrichment.ports.item_pictures import ItemPictures  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import (
    EnrichmentRepos,
    EnrichmentUnitOfWork,
)
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import StaleVersionError
from app.shared_kernel.short_lived_store import ShortLivedStore  # noqa: TC001

if TYPE_CHECKING:
    from app.modules.enrichment.domain.undo import LinkUndo, UndoRecord
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()

UNDO = Origin(cause="undo")


@dataclass(kw_only=True)
class UndoReviewCommand:
    """Request to undo an apply, by the token the apply gave."""

    item_id: uuid.UUID
    undo_id: str


@dataclass(frozen=True, kw_only=True)
class UndoResult:
    """The item's version after it was put back."""

    version: datetime


class UndoReview(CommandHandler[EnrichmentUnitOfWork, UndoReviewCommand, UndoResult]):
    """Put an item back as it was before an apply, while nothing has changed since.

    The token only works for the person and the item it was made for, once, within
    an hour, and only while the item is still at the version the apply produced, so
    it can never overwrite something the person did afterwards. The pictures the apply
    kept are deleted. The mapping the apply remembered for the type is left as it is.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_WRITE)

    def __init__(
        self,
        uow: EnrichmentUnitOfWork,
        guard: AccessGuard,
        item_fields: ItemFields,
        store: ShortLivedStore,
        pictures: ItemPictures,
    ) -> None:
        super().__init__(uow, guard)
        self._item_fields = item_fields
        self._store = store
        self._pictures = pictures

    async def _handle(self, command: UndoReviewCommand, actor: Actor) -> UndoResult:
        """Check the token and the item, write the old values back and commit."""
        scope = self.scope(actor)
        item = await self._item_fields.get(command.item_id, scope=scope)
        if item is None:
            raise ItemNotFoundError(f"Item {command.item_id} not found")
        record = await recall(self._store, command.undo_id)
        if (
            record is None
            or not scope.covers(record.owner_id)
            or record.item_id != command.item_id
        ):
            raise UndoUnavailableError("This can no longer be undone.")
        if item.version != record.version:
            raise StaleVersionError(
                "This item has changed since, so it was left alone."
            )
        async with self._uow as repos:
            # An apply that only kept pictures has no values to put back.
            version = record.version
            if not record.changes.is_empty:
                written = await self._item_fields.write(
                    command.item_id,
                    record.changes,
                    expected_version=record.version,
                    actor=actor,
                )
                version = written.version
            for link in record.links:
                await self._restore_link(repos, record, link, scope, actor)
            await self._uow.commit()
        await self._pictures.remove(actor, record.files)
        await forget(self._store, command.undo_id)
        logger.debug("review undone", item_id=command.item_id)
        return UndoResult(version=version)

    @staticmethod
    async def _restore_link(
        repos: EnrichmentRepos,
        record: UndoRecord,
        undo: LinkUndo,
        scope: ContentFilter,
        actor: Actor,
    ) -> None:
        """Remove the link the apply made, or put the one it changed back."""
        link = await repos.links.get_for_item(
            record.item_id, undo.provider, scope=scope
        )
        if undo.before is None:
            if link is not None:
                await repos.links.remove(link)
                await record_link(repos, actor, link_history.removed(link, UNDO))
            return
        if link is None:
            link = EnrichmentLink.create(
                record.owner_id,
                record.item_id,
                undo.provider,
                undo.before.kind,
                undo.before.external_id,
                undo.before.fields,
            )
            link.restore(undo.before)
            await repos.links.add(link)
            await record_link(repos, actor, link_history.added(link, UNDO))
            return
        before = link.state()
        link.restore(undo.before)
        await repos.links.save(link)
        await record_link(repos, actor, link_history.updated(before, link, UNDO))
