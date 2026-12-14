"""One record's page: the record, what its source links to it, and which are yours."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Final

from app.modules.enrichment.application.look_up_records import LookedUpRecord, looked_up
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.domain.errors import (
    ProviderBusyError,
    ProviderUnavailableError,
)

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.domain.provider import DataNotice
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.errors import NotFoundError

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.provider import RelatedRecords
    from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter

# Pictures of the same thing from other sources: each is a request to that source.
MAX_OTHER_PICTURES: Final = 3


@dataclass(kw_only=True)
class LookUpSourceRecordQuery:
    """Request for one record's page at one source."""

    provider: str
    kind: str
    external_id: str


@dataclass(frozen=True, kw_only=True)
class RelatedGroup:
    """Records the source links to this one, which are yours, and the types for them."""

    key: str
    label: str
    kind: str
    kind_label: str
    records: list[LookedUpRecord]
    type_ids: tuple[uuid.UUID, ...]
    # How many the source has, when `records` is only the first of them.
    total: int | None = None


@dataclass(frozen=True, kw_only=True)
class SourcePicture:
    """A picture of the record, or of the same thing at another source."""

    provider: str
    provider_label: str
    kind: str
    external_id: str
    image: str
    url: str | None


@dataclass(frozen=True, kw_only=True)
class SourceRecordView:
    """A record's page as the person sees it."""

    provider: str
    provider_label: str
    kind: str
    kind_label: str
    record: LookedUpRecord
    summary: str | None
    type_ids: tuple[uuid.UUID, ...]
    groups: list[RelatedGroup]
    pictures: list[SourcePicture]
    notice: DataNotice | None = None


class LookUpSourceRecord(
    QueryHandler[EnrichmentRepos, LookUpSourceRecordQuery, SourceRecordView]
):
    """Show one record, what its source links to it, and which of those are yours.

    Each linked record lists the person's items matched to it, and each group the
    person's item types whose saved sources take its kind, so a missing one can be
    added as one of them. The pictures are the record's own, then the same thing's at
    the other turned-on sources the person's items are matched at; one that cannot be
    had is left out. Nothing is created or linked.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_READ)

    def __init__(
        self,
        repos: EnrichmentRepos,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
    ) -> None:
        super().__init__(repos, guard)
        self._registry = registry
        self._settings = settings

    async def _handle(
        self, query: LookUpSourceRecordQuery, actor: Actor
    ) -> SourceRecordView:
        enabled = {p.info.key: p for p in await self._registry.enabled(self._settings)}
        provider = enabled.get(query.provider)
        kind = provider.info.kind(query.kind) if provider else None
        if provider is None or kind is None:
            msg = f"No turned-on source offers '{query.kind}' at '{query.provider}'."
            raise NotFoundError(msg)
        page = await provider.record(query.kind, query.external_id)
        scope = self.scope(actor)
        key = provider.info.key
        types: dict[str, tuple[uuid.UUID, ...]] = {}
        for source in await self._repos.type_sources.list_all(scope=scope):
            if source.provider == key:
                types[source.kind] = (*types.get(source.kind, ()), source.type_id)
        [own] = await looked_up(self._repos, key, query.kind, [page.record], scope)
        items = own.item_ids
        groups = [await self._group(provider, g, types, scope) for g in page.related]
        pictures = []
        if page.record.image:
            pictures.append(
                SourcePicture(
                    provider=key,
                    provider_label=provider.info.label,
                    kind=query.kind,
                    external_id=page.record.external_id,
                    image=page.record.image,
                    url=page.record.url,
                )
            )
        pictures += await self._pictures_elsewhere(items, key, enabled, scope)
        return SourceRecordView(
            provider=key,
            provider_label=provider.info.label,
            kind=query.kind,
            kind_label=kind.label,
            record=own,
            summary=page.summary,
            type_ids=types.get(query.kind, ()),
            groups=groups,
            pictures=pictures,
            notice=provider.info.notice_for(query.kind, page.record.external_id),
        )

    async def _group(
        self,
        provider: EnrichmentProvider,
        group: RelatedRecords,
        types: dict[str, tuple[uuid.UUID, ...]],
        scope: ContentFilter,
    ) -> RelatedGroup:
        """A linked group, each record with the items matched to it."""
        records = await looked_up(
            self._repos, provider.info.key, group.kind, list(group.records), scope
        )
        kind = provider.info.kind(group.kind)
        return RelatedGroup(
            key=group.key,
            label=group.label,
            kind=group.kind,
            kind_label=kind.label if kind else group.kind,
            records=records,
            type_ids=types.get(group.kind, ()),
            total=group.total,
        )

    async def _pictures_elsewhere(
        self,
        items: tuple[uuid.UUID, ...],
        this: str,
        enabled: dict[str, EnrichmentProvider],
        scope: ContentFilter,
    ) -> list[SourcePicture]:
        """The same thing's picture at each other source the person's items are at."""
        seen: set[tuple[str, str, str]] = set()
        pictures: list[SourcePicture] = []
        for item in items:
            for link in await self._repos.links.list_for_item(item, scope=scope):
                other = enabled.get(link.provider)
                address = (link.provider, link.kind, link.external_id)
                if link.provider == this or other is None or address in seen:
                    continue
                seen.add(address)
                if len(seen) > MAX_OTHER_PICTURES:
                    return pictures
                try:
                    found = await other.record(link.kind, link.external_id)
                except NotFoundError, ProviderUnavailableError, ProviderBusyError:
                    continue
                if found.record.image:
                    pictures.append(
                        SourcePicture(
                            provider=link.provider,
                            provider_label=other.info.label,
                            kind=link.kind,
                            external_id=link.external_id,
                            image=found.record.image,
                            url=found.record.url,
                        )
                    )
        return pictures
