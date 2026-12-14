import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

from app.modules.enrichment.application.offered_choices import with_choices
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.type_sources import source_for_item
from app.modules.enrichment.domain.errors import ItemNotFoundError
from app.modules.enrichment.domain.new_choices import (
    ChoiceOffer,
    NewChoice,
    choice_offers,
)
from app.modules.enrichment.domain.new_fields import NewField
from app.modules.enrichment.domain.places import ChosenPlace, with_places
from app.modules.enrichment.domain.regions import localise
from app.modules.enrichment.domain.review import ReviewRow, build_rows

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_fields import ItemFields  # noqa: TC001
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class ReviewItemQuery:
    """Request to preview what a record at a source would change on an item.

    `external_id` names the record to look at; without it the record the item is
    already matched to is used. `new_fields` are reviewed as if the item had them.
    """

    item_id: uuid.UUID
    provider: str
    external_id: str | None = None
    # Where the person has chosen some fields to go, over what the type remembers.
    mapping: dict[str, str] = field(default_factory=dict)
    new_fields: list[NewField] = field(default_factory=list)
    new_choices: list[NewChoice] = field(default_factory=list)
    # The match chosen for each source field that names a place without a point.
    places: dict[str, ChosenPlace] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class ReviewResult:
    """What a source would change on an item, field by field."""

    rows: list[ReviewRow]
    external_id: str
    kind: str
    linked: bool
    attribution: str | None
    can_apply: bool
    version: datetime
    fields: dict[str, str]
    own_fields: list[str]
    taken_keys: list[str]
    choice_offers: list[ChoiceOffer]
    provider: str


class ReviewItem(QueryHandler[EnrichmentRepos, ReviewItemQuery, ReviewResult]):
    """Preview an enrichment: each source field next to what the item holds.

    It asks the source for the record and reads the item, and writes nothing: the
    item and its link are as they were. The type's stored mapping decides where a
    field goes, with a proposal for what it leaves out.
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

    async def _handle(self, query: ReviewItemQuery, actor: Actor) -> ReviewResult:
        """Return the rows of the review."""
        scope = self.scope(actor)
        item = await self._item_fields.get(query.item_id, scope=scope)
        if item is None:
            raise ItemNotFoundError(f"Item {query.item_id} not found")
        item = item.with_new_fields(query.new_fields)
        item = await with_choices(item, query.new_choices, self._item_fields, actor)
        source = await source_for_item(
            self._repos, self._item_types, query.item_id, query.provider, scope
        )
        provider = await self._registry.require_enabled(self._settings, query.provider)
        link = await self._repos.links.get_for_item(
            query.item_id, query.provider, scope=scope
        )
        external_id = query.external_id or (link.external_id if link else None)
        if external_id is None:
            raise ValidationError("Choose a record to look at first.")
        record = localise(await provider.fetch(source.kind, external_id), item)
        record = replace(record, fields=with_places(record.fields, query.places))
        # What was applied before only speaks for the record it was applied from.
        same_record = link is not None and link.external_id == record.external_id
        mapping = {
            **source.mapping,
            **(link.own_mapping if link is not None else {}),
            **query.mapping,
        }
        rows = build_rows(
            record.fields,
            mapping,
            item,
            link.fields if link is not None and same_record else {},
            provider.info.field_names,
        )
        return ReviewResult(
            rows=rows,
            external_id=record.external_id,
            kind=source.kind,
            linked=same_record,
            attribution=provider.info.attribution,
            can_apply=provider.info.storage_allowed,
            version=item.version,
            fields={key: info.label for key, info in item.fields.items()},
            own_fields=[key for key, info in item.fields.items() if info.own],
            taken_keys=item.taken_keys,
            provider=query.provider,
            choice_offers=choice_offers(
                record.fields, mapping, item.fields, provider.info.field_names
            ),
        )
