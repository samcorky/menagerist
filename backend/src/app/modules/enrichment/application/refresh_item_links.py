import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.modules.enrichment.ports.enrichment_provider import AsksAfresh

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import NotFoundError

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
    from app.modules.enrichment.domain.provider import EnrichedRecord
    from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class RefreshItemLinksCommand:
    """Request to read an item's matches again.

    Without `fresh`, only matches with no picture kept are read, and a copy the
    source cache holds will do: what an item page asks for as it opens. With it,
    every match (or those of `providers`) is read from its source now.
    """

    item_id: uuid.UUID
    providers: tuple[str, ...] | None = None
    fresh: bool = False


@dataclass(frozen=True, kw_only=True)
class SourceNotRead:
    """A source that could not be read, and why."""

    provider: str
    message: str


@dataclass(frozen=True, kw_only=True)
class RefreshedLinks:
    """What reading an item's matches again did."""

    pictures: int = 0
    read: list[str] = field(default_factory=list)
    failed: list[SourceNotRead] = field(default_factory=list)


class RefreshItemLinks(
    CommandHandler[EnrichmentUnitOfWork, RefreshItemLinksCommand, RefreshedLinks]
):
    """Read an item's matches again, keeping the record and picture each gives.

    The record is read from the source, and what it gives is kept on the match:
    the record, where the source's terms allow it, and its picture's reference.
    Nothing the client sends is trusted. A source that is off or gone is skipped,
    and one that cannot answer is reported without failing the rest.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_WRITE)

    def __init__(
        self,
        uow: EnrichmentUnitOfWork,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        item_types: ItemTypes,
    ) -> None:
        super().__init__(uow, guard)
        self._registry = registry
        self._settings = settings
        self._item_types = item_types

    async def _handle(
        self, command: RefreshItemLinksCommand, actor: Actor
    ) -> RefreshedLinks:
        """Read what is asked for, keep what it gave and commit."""
        scope = self.scope(actor)
        if await self._item_types.of_item(command.item_id, scope=scope) is None:
            raise ItemNotFoundError(f"Item {command.item_id} not found")
        enabled = {p.info.key: p for p in await self._registry.enabled(self._settings)}
        pictures, read, failed = 0, list[str](), list[SourceNotRead]()
        async with self._uow as repos:
            for link in await repos.links.list_for_item(command.item_id, scope=scope):
                provider = enabled.get(link.provider)
                if provider is None or not _asked_for(command, link):
                    continue
                try:
                    record = await _read(provider, link, fresh=command.fresh)
                except (
                    NotFoundError,
                    ProviderUnavailableError,
                    ProviderBusyError,
                ) as error:
                    failed.append(
                        SourceNotRead(provider=link.provider, message=str(error))
                    )
                    continue
                read.append(link.provider)
                before = link.updated_at
                if provider.info.storage_allowed:
                    link.keep(record)
                if record.image and record.image != link.image:
                    link.see_picture(record.image)
                    pictures += 1
                if link.updated_at != before:
                    await repos.links.save(link)
            await self._uow.commit()
        return RefreshedLinks(pictures=pictures, read=read, failed=failed)


def _asked_for(command: RefreshItemLinksCommand, link: EnrichmentLink) -> bool:
    """Whether to read this match: one of `providers`, and fresh or pictureless."""
    if command.providers is not None and link.provider not in command.providers:
        return False
    return command.fresh or not link.image


async def _read(
    provider: EnrichmentProvider, link: EnrichmentLink, *, fresh: bool
) -> EnrichedRecord:
    if fresh and isinstance(provider, AsksAfresh):
        return await provider.fetch_afresh(link.kind, link.external_id)
    return await provider.fetch(link.kind, link.external_id)
