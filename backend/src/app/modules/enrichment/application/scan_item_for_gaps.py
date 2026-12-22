"""Look at what an item's sources link to it, and where the collection falls short."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.application.look_up_records import LookedUpRecord, looked_up
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.domain.collection_finding import (
    GAP_HUBS,
    GROUP_CAP,
    MIN_OWNED,
    CollectionFinding,
    CollectionFindingKind,
    MissingRecord,
    is_gap,
)
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderBusyError,
    ProviderUnavailableError,
)

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_connections import ItemConnections  # noqa: TC001
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import NotFoundError

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
    from app.modules.enrichment.domain.provider import (
        Candidate,
        RelatedRecords,
        SourceRecord,
    )
    from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class ScanItemForGapsCommand:
    """Request to look for gaps around one item."""

    item_id: uuid.UUID


@dataclass(frozen=True, kw_only=True)
class ItemScanOutcome:
    """What a scan of one item came to.

    `found` counts the gaps it recorded or refreshed. `failed` pairs a source with why
    it could not be read, and `wait` is the seconds to leave before a source that was
    busy is tried again.
    """

    item_id: uuid.UUID
    found: int = 0
    failed: tuple[tuple[str, str], ...] = ()
    wait: int | None = None


class ScanItemForGaps(
    CommandHandler[EnrichmentUnitOfWork, ScanItemForGapsCommand, ItemScanOutcome]
):
    """Find the gaps and missing connections around an item, and keep what is found.

    For each source the item is matched at, it reads the record's page and then, for
    each collection, director, creator or author it names, that hub's own page, which
    lists every work of that kind. When the person has at least two of them and not
    all, the gap is kept as a finding; one that is closed is removed, and one the
    person has set aside stays set aside.

    Where a record names several people the person has as items (a film's cast) and
    the item is not connected to all of them, that is kept too, as a connection
    finding, once at least two of them are the person's own. It changes nothing of
    the person's own, and no transaction is held while a source is asked.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_WRITE)

    def __init__(
        self,
        uow: EnrichmentUnitOfWork,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        item_types: ItemTypes,
        connections: ItemConnections,
    ) -> None:
        super().__init__(uow, guard)
        self._connections = connections
        self._registry = registry
        self._settings = settings
        self._item_types = item_types

    async def _handle(
        self, command: ScanItemForGapsCommand, actor: Actor
    ) -> ItemScanOutcome:
        """Read each of the item's matched records, then keep the gaps found."""
        scope = self.scope(actor)
        if await self._item_types.of_item(command.item_id, scope=scope) is None:
            raise ItemNotFoundError(f"Item {command.item_id} not found")
        async with self._uow as repos:
            links = await repos.links.list_for_item(command.item_id, scope=scope)
        enabled = {p.info.key: p for p in await self._registry.enabled(self._settings)}
        found = 0
        failed: list[tuple[str, str]] = []
        for link in links:
            provider = enabled.get(link.provider)
            if provider is None:
                continue
            try:
                found += await self._scan(provider, link, command.item_id, actor)
            except ProviderBusyError as error:
                return ItemScanOutcome(
                    item_id=command.item_id,
                    found=found,
                    failed=(*failed, (link.provider, str(error))),
                    wait=error.retry_after or 1,
                )
            except (NotFoundError, ProviderUnavailableError) as error:
                failed.append((link.provider, str(error)))
        logger.debug("item scanned", item_id=command.item_id, gaps=found)
        return ItemScanOutcome(
            item_id=command.item_id, found=found, failed=tuple(failed)
        )

    async def _scan(
        self,
        provider: EnrichmentProvider,
        link: EnrichmentLink,
        item_id: uuid.UUID,
        actor: Actor,
    ) -> int:
        """Keep the findings around one matched record; how many were found."""
        page = await provider.record(link.kind, link.external_id)
        found = 0
        for group in page.related:
            if (provider.info.key, group.key) in GAP_HUBS:
                for hub in group.records:
                    found += await self._hub(provider, link.kind, group, hub, actor)
            if group.kind == "person":
                found += await self._people(provider, link, page, group, item_id, actor)
        return found

    async def _people(
        self,
        provider: EnrichmentProvider,
        link: EnrichmentLink,
        page: SourceRecord,
        group: RelatedRecords,
        item_id: uuid.UUID,
        actor: Actor,
    ) -> int:
        """Keep a finding for the group's people the item lacks; 1 if there is one."""
        scope = self.scope(actor)
        key = provider.info.key
        async with self._uow as repos:
            records = await looked_up(repos, key, "person", list(group.records), scope)
            existing = await repos.findings.get_by_key(
                key, link.kind, link.external_id, group.key, scope=scope
            )
        # The same person can be listed twice (an actor who also directs).
        mine = {i: r for r in records for i in r.item_ids if i != item_id}
        apart = (
            await self._connections.connected(item_id, list(mine), scope=scope)
            if mine
            else set()
        )
        unconnected = {i: r for i, r in mine.items() if i not in apart}
        async with self._uow as repos:
            if len(mine) < MIN_OWNED or not unconnected:
                if existing is not None:
                    await repos.findings.remove(existing)
                    await self._uow.commit()
                return 0
            people = tuple(
                MissingRecord(
                    external_id=r.candidate.external_id, title=r.candidate.title
                )
                for r in unconnected.values()
            )
            if existing is None:
                await repos.findings.add(
                    CollectionFinding.create(
                        actor.id,
                        provider=key,
                        hub_kind=link.kind,
                        hub_id=link.external_id,
                        hub_title=page.record.title,
                        group_label=group.label,
                        work_kind=group.key,
                        have=len(unconnected),
                        total=len(mine),
                        at_least=False,
                        missing=people,
                        owned_item_ids=tuple(unconnected),
                        kind=CollectionFindingKind.CONNECTION,
                        item_id=item_id,
                    )
                )
            else:
                existing.refresh(
                    hub_title=page.record.title,
                    have=len(unconnected),
                    total=len(mine),
                    at_least=False,
                    missing=people,
                    owned_item_ids=tuple(unconnected),
                    item_id=item_id,
                )
                await repos.findings.save(existing)
            await self._uow.commit()
        return 1

    async def _hub(
        self,
        provider: EnrichmentProvider,
        work_kind: str,
        group: RelatedRecords,
        hub: Candidate,
        actor: Actor,
    ) -> int:
        """Count what the person has of one hub's works; 1 if it is a gap, else 0."""
        page = await provider.record(group.kind, hub.external_id)
        works = next((g for g in page.related if g.kind == work_kind), None)
        if works is None:
            return 0
        scope = self.scope(actor)
        key = provider.info.key
        async with self._uow as repos:
            records = await looked_up(repos, key, work_kind, list(works.records), scope)
            mine = [r for r in records if r.item_ids or r.edition_item_ids]
            listed = works.total or len(records)
            existing = await repos.findings.get_by_key(
                key, group.kind, hub.external_id, work_kind, scope=scope
            )
            if not is_gap(owned=len(mine), listed=listed):
                if existing is not None:
                    await repos.findings.remove(existing)
                    await self._uow.commit()
                return 0
            at_least = works.total is None and len(records) >= GROUP_CAP
            if existing is None:
                await repos.findings.add(
                    CollectionFinding.create(
                        actor.id,
                        provider=key,
                        hub_kind=group.kind,
                        hub_id=hub.external_id,
                        hub_title=hub.title,
                        group_label=works.label,
                        work_kind=work_kind,
                        have=len(mine),
                        total=listed,
                        at_least=at_least,
                        missing=_missing(records),
                        owned_item_ids=_owned(mine),
                    )
                )
            else:
                existing.refresh(
                    hub_title=hub.title,
                    have=len(mine),
                    total=listed,
                    at_least=at_least,
                    missing=_missing(records),
                    owned_item_ids=_owned(mine),
                )
                await repos.findings.save(existing)
            await self._uow.commit()
        return 1


def _missing(records: list[LookedUpRecord]) -> tuple[MissingRecord, ...]:
    return tuple(
        MissingRecord(
            external_id=r.candidate.external_id,
            title=r.candidate.title,
            details=r.candidate.details,
            image=r.candidate.image,
            url=r.candidate.url,
        )
        for r in records
        if not (r.item_ids or r.edition_item_ids)
    )


def _owned(records: list[LookedUpRecord]) -> tuple[uuid.UUID, ...]:
    return tuple(
        dict.fromkeys(
            item for r in records for item in (*r.item_ids, *r.edition_item_ids)
        )
    )
