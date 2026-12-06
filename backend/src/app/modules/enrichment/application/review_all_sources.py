"""Previewing what all of a type's sources would change on an item, in one review."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

from app.modules.enrichment.application.offered_choices import with_choices
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.read_all_sources import (
    SourceReader,
    SourceState,
)
from app.modules.enrichment.domain.combined_review import (
    CombinedRow,
    UnmappedField,
    combine,
)
from app.modules.enrichment.domain.errors import ItemNotFoundError
from app.modules.enrichment.domain.new_choices import (
    ChoiceOffer,
    NewChoice,
    choice_offers,
)
from app.modules.enrichment.domain.new_fields import NewField

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_fields import ItemFields  # noqa: TC001
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class ReviewAllSourcesQuery:
    """Request to preview what every source of an item's type would change.

    `records` names, by provider, a record to read instead of the one the item is
    matched to. `mappings` is where the person has chosen some fields to go, by
    provider and then by the source's field name. `new_fields` are reviewed as if
    the item had them.
    """

    item_id: uuid.UUID
    records: dict[str, str] = field(default_factory=dict)
    mappings: dict[str, dict[str, str]] = field(default_factory=dict)
    new_fields: list[NewField] = field(default_factory=list)
    new_choices: list[NewChoice] = field(default_factory=list)


@dataclass(frozen=True, kw_only=True)
class AllSourcesReview:
    """What the sources say about an item, field by field."""

    rows: list[CombinedRow]
    unmapped: list[UnmappedField]
    sources: list[SourceState]
    version: datetime
    fields: dict[str, str]
    own_fields: list[str]
    taken_keys: list[str]
    # By source, what could be added as a choice.
    choice_offers: dict[str, list[ChoiceOffer]]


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
        self._reader = SourceReader(registry, settings, item_types)
        self._item_fields = item_fields

    async def _handle(
        self, query: ReviewAllSourcesQuery, actor: Actor
    ) -> AllSourcesReview:
        """Read each source that can be, and put what they say side by side."""
        scope = self.scope(actor)
        item = await self._item_fields.get(query.item_id, scope=scope)
        if item is None:
            raise ItemNotFoundError(f"Item {query.item_id} not found")
        item = item.with_new_fields(query.new_fields)
        item = await with_choices(item, query.new_choices, self._item_fields, actor)
        found = await self._reader.read(
            self._repos,
            query.item_id,
            records=query.records,
            mappings=query.mappings,
            scope=scope,
        )
        review = combine(found.values, item, given=found.given, order=found.order)
        return AllSourcesReview(
            rows=review.rows,
            unmapped=review.unmapped,
            sources=found.states,
            version=item.version,
            fields={key: info.label for key, info in item.fields.items()},
            own_fields=[key for key, info in item.fields.items() if info.own],
            taken_keys=item.taken_keys,
            choice_offers={
                values.provider: choice_offers(
                    values.record, values.mapping, item.fields, values.names
                )
                for values in found.values
            },
        )
