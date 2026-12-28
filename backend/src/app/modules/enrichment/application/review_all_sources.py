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
    SourceField,
    combine,
)
from app.modules.enrichment.domain.errors import ItemNotFoundError
from app.modules.enrichment.domain.new_choices import (
    ChoiceOffer,
    NewChoice,
    choice_offers,
)
from app.modules.enrichment.domain.new_fields import NewField
from app.modules.enrichment.domain.places import ChosenPlace

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_fields import ItemFields  # noqa: TC001
from app.modules.enrichment.ports.item_pictures import HeldPictures, ItemPictures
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

    `providers` limits it to those of the type's sources; all of them without it.
    `records` names, by provider, a record to read instead of the one the item is
    matched to. `mappings` is where the person has chosen some fields to go, by
    provider and then by the source's field name. `new_fields` are reviewed as if
    the item had them.
    """

    item_id: uuid.UUID
    providers: tuple[str, ...] | None = None
    # Read what is kept on the item's matches rather than asking the sources.
    kept: bool = False
    records: dict[str, str] = field(default_factory=dict)
    mappings: dict[str, dict[str, str]] = field(default_factory=dict)
    # The match chosen for a named place, by provider and then by source field.
    places: dict[str, dict[str, ChosenPlace]] = field(default_factory=dict)
    new_fields: list[NewField] = field(default_factory=list)
    new_choices: list[NewChoice] = field(default_factory=list)


@dataclass(frozen=True, kw_only=True)
class OfferedPicture:
    """A picture a source offers for the record it was read from.

    `saved` is whether the item already holds a copy of it.
    """

    provider: str
    label: str
    ref: str
    saved: bool


@dataclass(frozen=True, kw_only=True)
class AllSourcesReview:
    """What the sources say about an item, field by field."""

    rows: list[CombinedRow]
    unmapped: list[SourceField]
    # The source fields that give a row its value, for a person to send elsewhere.
    placed: list[SourceField]
    sources: list[SourceState]
    version: datetime
    fields: dict[str, str]
    own_fields: list[str]
    taken_keys: list[str]
    # By source, what could be added as a choice.
    choice_offers: dict[str, list[ChoiceOffer]]
    # The pictures of sources whose terms let them be kept, one for each record read.
    pictures: list[OfferedPicture]
    # Whether the item has a cover, which a picture kept as the cover would replace.
    has_cover: bool = False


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
        pictures: ItemPictures,
    ) -> None:
        super().__init__(repos, guard)
        self._reader = SourceReader(registry, settings, item_types)
        self._item_fields = item_fields
        self._pictures = pictures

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
            places=query.places,
            scope=scope,
            item=item,
            providers=query.providers,
            kept=query.kept,
        )
        review = combine(found.values, item, given=found.given, order=found.order)
        offered = [
            read for read in found.read if read.pictures_saveable and read.record.image
        ]
        held = (
            await self._pictures.held(actor, query.item_id)
            if offered
            else HeldPictures()
        )
        return AllSourcesReview(
            rows=review.rows,
            unmapped=review.unmapped,
            placed=review.placed,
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
            pictures=[
                OfferedPicture(
                    provider=read.source.provider,
                    label=read.label,
                    ref=read.record.image,
                    saved=(read.source.provider, read.record.image)
                    in held.from_sources,
                )
                for read in offered
                if read.record.image
            ],
            has_cover=held.has_cover,
        )
