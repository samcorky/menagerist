import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Final

import structlog

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.type_sources import kind_for_item
from app.modules.enrichment.domain.rejected_match import RejectedMatch

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import ConflictError, ValidationError

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()

# The title and detail are only kept to name the record in a list.
_MAX_TEXT: Final = 200


@dataclass(kw_only=True)
class RejectMatchCommand:
    """Request to say a record at a source is not the item."""

    item_id: uuid.UUID
    provider: str
    external_id: str
    title: str
    detail: str | None = None


class RejectMatch(
    CommandHandler[EnrichmentUnitOfWork, RejectMatchCommand, RejectedMatch]
):
    """Rule a source record out for an item, so it is not offered or matched again.

    Ruling the same record out twice keeps the first. The record the item is matched
    to cannot be ruled out: it has to be unlinked first. Nothing is asked of the
    source, so this works while it is turned off.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_WRITE)

    def __init__(
        self, uow: EnrichmentUnitOfWork, guard: AccessGuard, item_types: ItemTypes
    ) -> None:
        super().__init__(uow, guard)
        self._item_types = item_types

    async def _handle(self, command: RejectMatchCommand, actor: Actor) -> RejectedMatch:
        """Store the rejection and commit."""
        scope = self.scope(actor)
        external_id = command.external_id.strip()
        title = command.title.strip()[:_MAX_TEXT]
        if not external_id or not title:
            raise ValidationError("Say which record is not a match.")
        detail = (command.detail or "").strip()[:_MAX_TEXT] or None
        async with self._uow as repos:
            kind = await kind_for_item(
                repos, self._item_types, command.item_id, command.provider, scope
            )
            link = await repos.links.get_for_item(
                command.item_id, command.provider, scope=scope
            )
            if link is not None and link.external_id == external_id:
                msg = "The item is matched to this record. Unlink it first."
                raise ConflictError(msg)
            existing = await repos.rejections.get(
                command.item_id, command.provider, external_id, scope=scope
            )
            if existing is not None:
                return existing
            rejection = RejectedMatch.create(
                actor.id,
                command.item_id,
                command.provider,
                kind,
                external_id,
                title,
                detail,
            )
            await repos.rejections.add(rejection)
            await self._uow.commit()
        logger.debug(
            "match rejected", item_id=command.item_id, provider=command.provider
        )
        return rejection
