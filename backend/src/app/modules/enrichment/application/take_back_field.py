"""Taking back what one source gave one field of an item."""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.record_link_history import record_link
from app.modules.enrichment.application.undo_store import keep
from app.modules.enrichment.domain import link_history
from app.modules.enrichment.domain.errors import ItemNotFoundError, LinkNotFoundError
from app.modules.enrichment.domain.link_history import Origin
from app.modules.enrichment.domain.undo import LinkUndo, UndoRecord, build_undo

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_fields import ItemFields  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.short_lived_store import ShortLivedStore  # noqa: TC001

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class TakeBackFieldCommand:
    """Request to clear what `provider` gave the item's field `target`."""

    item_id: uuid.UUID
    provider: str
    target: str


@dataclass(frozen=True, kw_only=True)
class TakeBackResult:
    """The item's new version, and the token to undo this with."""

    version: datetime
    undo_id: str | None


class TakeBackField(
    CommandHandler[EnrichmentUnitOfWork, TakeBackFieldCommand, TakeBackResult]
):
    """Clear one field of what a source gave it, leaving everything else.

    Only while the field still holds what the source gave: a value the person has
    edited since is theirs and is not touched, and in a list only the entries the
    source gave go. The link forgets that the source gave the field, so the next review
    treats it as new, and nothing else about the link changes. One undo puts the field
    and the link back.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_WRITE)

    def __init__(
        self,
        uow: EnrichmentUnitOfWork,
        guard: AccessGuard,
        item_fields: ItemFields,
        store: ShortLivedStore,
    ) -> None:
        super().__init__(uow, guard)
        self._item_fields = item_fields
        self._store = store

    async def _handle(
        self, command: TakeBackFieldCommand, actor: Actor
    ) -> TakeBackResult:
        """Check the field still holds what the source gave, clear it and commit."""
        scope = self.scope(actor)
        item = await self._item_fields.get(command.item_id, scope=scope)
        if item is None:
            raise ItemNotFoundError(f"Item {command.item_id} not found")
        async with self._uow as repos:
            link = await repos.links.get_for_item(
                command.item_id, command.provider, scope=scope
            )
            if link is None:
                msg = f"This item is not matched to '{command.provider}'."
                raise LinkNotFoundError(msg)
            changes = link.take_back(item, command.target)
            before = link.state()
            written = await self._item_fields.write(
                command.item_id,
                changes,
                expected_version=item.version,
                actor=actor,
            )
            link.forget(command.target)
            await repos.links.save(link)
            await record_link(
                repos,
                actor,
                link_history.updated(before, link, Origin(cause="edit")),
            )
            await self._uow.commit()
        undo_id = await keep(
            self._store,
            UndoRecord(
                owner_id=actor.id,
                item_id=command.item_id,
                version=written.version,
                changes=build_undo(item, changes),
                links=(LinkUndo(provider=command.provider, before=before),),
            ),
        )
        logger.debug("field taken back", item_id=command.item_id, field=command.target)
        return TakeBackResult(version=written.version, undo_id=undo_id)
