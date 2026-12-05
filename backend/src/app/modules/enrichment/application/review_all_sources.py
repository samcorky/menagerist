"""Previewing what all of a type's sources would change on an item, in one review."""

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.type_sources import own_or_inherited
from app.modules.enrichment.domain.combined_review import (
    CombinedRow,
    SourceValues,
    UnmappedField,
    combine,
)
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderBusyError,
    ProviderUnavailableError,
    SourceNotUsedError,
    UnknownProviderError,
)
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_fields import ItemFields  # noqa: TC001
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.errors import NotFoundError

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.provider import EnrichedRecord
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter


class SourceStatus(StrEnum):
    """Whether a source took part in a review, and if not, why."""

    READ = "read"
    NOT_MATCHED = "not_matched"
    OFF = "off"
    UNAVAILABLE = "unavailable"
    # Its terms do not let its values be kept, so there is nothing to choose from it.
    NOT_KEPT = "not_kept"


@dataclass(frozen=True, kw_only=True)
class SourceState:
    """One of the type's sources, as the review found it.

    `message` says why a source could not be read. `linked` is whether the record
    read is the one the item is matched to.
    """

    provider: str
    label: str
    kind: str
    status: SourceStatus
    message: str | None = None
    external_id: str | None = None
    linked: bool = False
    attribution: str | None = None


@dataclass(kw_only=True)
class ReviewAllSourcesQuery:
    """Request to preview what every source of an item's type would change.

    `records` names, by provider, a record to read instead of the one the item is
    matched to. `mappings` is where the person has chosen some fields to go, by
    provider and then by the source's field name.
    """

    item_id: uuid.UUID
    records: dict[str, str] = field(default_factory=dict)
    mappings: dict[str, dict[str, str]] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class AllSourcesReview:
    """What the sources say about an item, field by field."""

    rows: list[CombinedRow]
    unmapped: list[UnmappedField]
    sources: list[SourceState]
    version: datetime
    fields: dict[str, str]


@dataclass(frozen=True, kw_only=True)
class _Ask:
    """A source ready to be read, with what the item last applied from it."""

    source: TypeSource
    provider: EnrichmentProvider
    external_id: str
    link: EnrichmentLink | None


class ReviewAllSources(
    QueryHandler[EnrichmentRepos, ReviewAllSourcesQuery, AllSourcesReview]
):
    """Preview an enrichment from all of a type's sources at once.

    The sources are asked together and compared in the type's order. One that is off,
    unmatched or cannot be read is left out and says so; the rest are still compared.
    Nothing is written.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_READ)

    def __init__(
        self,
        repos: EnrichmentRepos,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        item_types: ItemTypes,
        item_fields: ItemFields,
    ) -> None:
        super().__init__(repos, guard)
        self._registry = registry
        self._settings = settings
        self._item_types = item_types
        self._item_fields = item_fields

    async def _handle(
        self, query: ReviewAllSourcesQuery, actor: Actor
    ) -> AllSourcesReview:
        """Read each source that can be, and put what they say side by side."""
        scope = self.scope(actor)
        item = await self._item_fields.get(query.item_id, scope=scope)
        if item is None:
            raise ItemNotFoundError(f"Item {query.item_id} not found")
        sources = await self._sources(query, scope)
        found: dict[str, SourceState] = {}
        asks: list[_Ask] = []
        for source in sources:
            state = await self._prepare(source, query, scope)
            if isinstance(state, _Ask):
                asks.append(state)
            else:
                found[source.provider] = state
        records = await asyncio.gather(*(self._fetch(ask) for ask in asks))
        values: list[SourceValues] = []
        for ask, record in zip(asks, records, strict=True):
            provider = ask.source.provider
            if isinstance(record, str):
                found[provider] = _state(
                    ask.source, ask.provider, SourceStatus.UNAVAILABLE, message=record
                )
                continue
            # What was applied before only speaks for the record it was applied from.
            linked = ask.link is not None and ask.link.external_id == record.external_id
            found[provider] = _state(
                ask.source,
                ask.provider,
                SourceStatus.READ,
                external_id=record.external_id,
                linked=linked,
            )
            values.append(
                SourceValues(
                    provider=provider,
                    record=record.fields,
                    mapping={
                        **ask.source.mapping,
                        **query.mappings.get(provider, {}),
                    },
                    hashes=ask.link.fields if ask.link is not None and linked else {},
                )
            )
        review = combine(values, item)
        return AllSourcesReview(
            rows=review.rows,
            unmapped=review.unmapped,
            sources=[found[source.provider] for source in sources],
            version=item.version,
            fields={key: info.label for key, info in item.fields.items()},
        )

    async def _sources(
        self, query: ReviewAllSourcesQuery, scope: ContentFilter
    ) -> list[TypeSource]:
        """Return the type's sources in order, refusing a choice for any other."""
        item = await self._item_types.of_item(query.item_id, scope=scope)
        sources = (
            []
            if item is None or item.type is None
            else await own_or_inherited(self._repos, item.type, scope)
        )
        if not sources:
            raise SourceNotUsedError("This item's type has no sources to enrich from.")
        used = {source.provider for source in sources}
        for provider in (*query.records, *query.mappings):
            if provider not in used:
                msg = f"This item is not set up to be enriched from '{provider}'."
                raise SourceNotUsedError(msg)
        return sources

    async def _prepare(
        self, source: TypeSource, query: ReviewAllSourcesQuery, scope: ContentFilter
    ) -> _Ask | SourceState:
        """Return what reading `source` takes, or why it is left out."""
        try:
            provider = self._registry.get(source.provider)
        except UnknownProviderError:
            return SourceState(
                provider=source.provider,
                label=source.provider,
                kind=source.kind,
                status=SourceStatus.OFF,
            )
        if not await self._settings.is_enabled(source.provider):
            return _state(source, provider, SourceStatus.OFF)
        if not provider.info.storage_allowed:
            return _state(source, provider, SourceStatus.NOT_KEPT)
        link = await self._repos.links.get_for_item(
            query.item_id, source.provider, scope=scope
        )
        external_id = query.records.get(source.provider) or (
            link.external_id if link else None
        )
        if external_id is None:
            return _state(source, provider, SourceStatus.NOT_MATCHED)
        return _Ask(
            source=source, provider=provider, external_id=external_id, link=link
        )

    @staticmethod
    async def _fetch(ask: _Ask) -> EnrichedRecord | str:
        """Return the record, or the sentence saying why it could not be read."""
        try:
            return await ask.provider.fetch(ask.source.kind, ask.external_id)
        except (ProviderUnavailableError, ProviderBusyError, NotFoundError) as error:
            return str(error)


def _state(
    source: TypeSource,
    provider: EnrichmentProvider,
    status: SourceStatus,
    *,
    message: str | None = None,
    external_id: str | None = None,
    linked: bool = False,
) -> SourceState:
    """Name `source` for a person."""
    return SourceState(
        provider=source.provider,
        label=provider.info.label,
        kind=source.kind,
        status=status,
        message=message,
        external_id=external_id,
        linked=linked,
        attribution=provider.info.attribution,
    )
