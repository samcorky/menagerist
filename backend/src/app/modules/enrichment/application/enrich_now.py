"""Enriching an item in one go, when every source's match and mapping are certain."""

import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.application.apply_all_sources import (
    AcceptedPicture,
    AcceptedValue,
    ApplyAllSources,
    ApplyAllSourcesCommand,
)
from app.modules.enrichment.application.auto_link_item import (
    AutoLinkItem,
    AutoLinkItemCommand,
    ItemLinkOutcome,
)
from app.modules.enrichment.application.match_by_name import link_by_name
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.read_all_sources import (
    SourceReader,
    SourceStatus,
)
from app.modules.enrichment.application.save_source_picture import SaveSourcePicture  # noqa: TC001
from app.modules.enrichment.domain.combined_review import CombinedRow, combine
from app.modules.enrichment.domain.errors import ItemNotFoundError

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_fields import ItemFields  # noqa: TC001
from app.modules.enrichment.ports.item_pictures import ItemPictures  # noqa: TC001
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.three_way import FieldStatus, is_empty

if TYPE_CHECKING:
    from app.modules.enrichment.application.read_all_sources import SourcesRead
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.review import ItemSnapshot
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()


class EnrichOutcome(StrEnum):
    """How an enrich in one go ended."""

    FILLED = "filled"
    NOTHING_TO_FILL = "nothing_to_fill"
    NEEDS_REVIEW = "needs_review"


@dataclass(kw_only=True)
class EnrichNowCommand:
    """Request to fill an item's empty fields from the sources that are certain.

    With `link` off, only the sources the item is linked at are read: nothing is
    matched first. `run_id` names the enrich run it is part of, so what every item of
    the run had written is undone together. With `cover` off, no picture is kept.
    """

    item_id: uuid.UUID
    link: bool = True
    run_id: uuid.UUID | None = None
    cover: bool = True


@dataclass(frozen=True, kw_only=True)
class EnrichNowResult:
    """What one go did, and what is left for a person to look at.

    `linked` are the sources the item was matched to by this go. `applied` are the item
    fields written and `skipped` those a source has a different value for, which are
    left alone. `filled_by` counts the fields each source gave.
    `review` says, by source, why it was not used, and `unanswered` holds those of
    them that were busy or down, so worth trying again. `outcome` is `NEEDS_REVIEW`
    when no source could be used at all.
    """

    outcome: EnrichOutcome
    linked: list[str] = field(default_factory=list)
    applied: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    filled_by: dict[str, int] = field(default_factory=dict)
    review: dict[str, str] = field(default_factory=dict)
    unanswered: dict[str, str] = field(default_factory=dict)
    group_id: uuid.UUID | None = None
    pictures: int = 0


class EnrichNow(
    CommandHandler[EnrichmentUnitOfWork, EnrichNowCommand, EnrichNowResult]
):
    """Match the item wherever the sources are certain, then fill what is empty.

    A source is certain when the item is matched to it, or its shared ids find exactly
    one record. Each such source's saved mapping is used, and only a field the item
    leaves empty is written: a value a person typed is never replaced, and where a
    source disagrees with it, the field is listed to be reviewed. A source that is not
    certain, or has no saved mapping yet, is left to a review. Everything written is
    undone together from the item's history, by the group returned.

    A type that chooses to (`enrich_pictures`) also has the first picture a source's
    terms let be kept become the cover of an item that has none; an undo takes it away.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_WRITE)

    def __init__(
        self,
        uow: EnrichmentUnitOfWork,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        item_types: ItemTypes,
        item_fields: ItemFields,
        pictures: ItemPictures,
        save_picture: SaveSourcePicture,
    ) -> None:
        super().__init__(uow, guard)
        self._linker = AutoLinkItem(
            uow, guard, registry, settings, item_types, item_fields
        )
        self._applier = ApplyAllSources(
            uow,
            guard,
            registry,
            settings,
            item_types,
            item_fields,
            pictures,
            save_picture,
        )
        self._reader = SourceReader(registry, settings, item_types)
        self._item_fields = item_fields
        self._pictures = pictures
        self._registry = registry
        self._settings = settings
        self._item_types = item_types

    async def _handle(self, command: EnrichNowCommand, actor: Actor) -> EnrichNowResult:
        """Link what is certain, read every source, and write the empty fields."""
        scope = self.scope(actor)
        async with self._uow as repos:
            before = {
                found.provider
                for found in await repos.links.list_for_item(
                    command.item_id, scope=scope
                )
            }
        link = AutoLinkItemCommand(item_id=command.item_id)
        linked = (
            await self._linker.handle(link, actor)
            if command.link
            else ItemLinkOutcome(item_id=command.item_id)
        )
        item = await self._item_fields.get(command.item_id, scope=scope)
        if item is None:
            raise ItemNotFoundError(f"Item {command.item_id} not found")
        # Matched by name, a record's ids can then find the item at the others.
        if command.link and await link_by_name(
            self._uow,
            self._registry,
            self._settings,
            self._item_types,
            command.item_id,
            item,
            actor,
            scope,
        ):
            linked = await self._linker.handle(link, actor)
        async with self._uow as repos:
            found = await self._reader.read(
                repos, command.item_id, records={}, mappings={}, scope=scope, item=item
            )
        # A source with no saved mapping starts from where the review would put its
        # fields, found by name and kind, and keeps it once the fields are written.
        seeds = _seeds(found, item)
        if seeds:
            async with self._uow as repos:
                found = await self._reader.read(
                    repos,
                    command.item_id,
                    records={},
                    mappings=seeds,
                    scope=scope,
                    item=item,
                )
        review = _why_not_used(found, linked.choose)
        unanswered = {
            state.provider: review[state.provider]
            for state in found.states
            if state.status is SourceStatus.UNAVAILABLE
        }
        # A source with nothing that fits has no mapping, so it gives no row.
        mapped = [values for values in found.values if values.mapping]
        rows = combine(mapped, item, given=found.given, order=found.order).rows
        fill = [row for row in rows if _fillable(row)]
        skipped = [row.target for row in rows if _differs(row)]
        matched = [
            state.provider
            for state in found.states
            if state.status is SourceStatus.READ and state.provider not in before
        ]
        wanted = (
            await self._cover_picture(command.item_id, found, actor, scope)
            if command.cover
            else []
        )
        if not fill and not wanted:
            outcome = (
                EnrichOutcome.NOTHING_TO_FILL
                if found.read
                else EnrichOutcome.NEEDS_REVIEW
            )
            return EnrichNowResult(
                outcome=outcome,
                linked=matched,
                skipped=skipped,
                review=review,
                unanswered=unanswered,
            )
        applied = await self._applier.handle(
            ApplyAllSourcesCommand(
                item_id=command.item_id,
                version=item.version,
                fields=[_accepted(row) for row in fill],
                mappings=seeds,
                pictures=wanted,
                run_id=command.run_id,
            ),
            actor,
        )
        logger.debug("item enriched", item_id=command.item_id, count=len(fill))
        return EnrichNowResult(
            outcome=EnrichOutcome.FILLED,
            linked=matched,
            applied=applied.applied,
            skipped=skipped,
            filled_by=_counts(fill),
            review=review,
            unanswered=unanswered,
            group_id=applied.group_id,
            pictures=applied.pictures,
        )

    async def _cover_picture(
        self,
        item_id: uuid.UUID,
        found: SourcesRead,
        actor: Actor,
        scope: ContentFilter,
    ) -> list[AcceptedPicture]:
        """The picture to keep as the cover, if the type asks and the item has none."""
        item_type = await self._item_types.of_item(item_id, scope=scope)
        if (
            item_type is None
            or item_type.type is None
            or not item_type.type.enrich_pictures
        ):
            return []
        held = await self._pictures.held(actor, item_id)
        if held.has_cover:
            return []
        for read in found.read:
            ref = read.record.image
            if (
                read.pictures_saveable
                and ref
                and (read.source.provider, ref) not in held.from_sources
            ):
                return [
                    AcceptedPicture(
                        provider=read.source.provider, ref=ref, as_cover=True
                    )
                ]
        return []


def _seeds(found: SourcesRead, item: ItemSnapshot) -> dict[str, dict[str, str]]:
    """Where each source with no saved mapping would put its fields, as a mapping.

    Tags are never guessed: what a source's tags mean for an item is for a person.
    """
    seeds: dict[str, dict[str, str]] = {}
    for values in found.values:
        if values.mapping:
            continue
        mapping = {
            offer.source_field: row.target
            for row in combine([values], item).rows
            if row.target != "tags"
            for offer in row.offers
            if offer.provider == values.provider
        }
        if mapping:
            seeds[values.provider] = mapping
    return seeds


def _fillable(row: CombinedRow) -> bool:
    """Whether the item has nothing in the field and a source has something for it."""
    return row.status is FieldStatus.NEW and is_empty(row.current)


def _differs(row: CombinedRow) -> bool:
    """Whether a source has a value for a field the item already holds differently.

    Not one the person has changed from what a source gave (theirs is chosen), nor a
    list the source only has more entries for: each run would list it again.
    """
    if row.status in (FieldStatus.SAME, FieldStatus.ITEM_EDITED) or _fillable(row):
        return False
    if isinstance(row.current, list) and isinstance(row.proposed, list):
        return any(entry not in row.proposed for entry in row.current)
    return True


def _accepted(row: CombinedRow) -> AcceptedValue:
    """The row as a value to take: a list as it is proposed."""
    if isinstance(row.proposed, list):
        return AcceptedValue(target=row.target)
    return AcceptedValue(target=row.target, provider=row.chosen_from[0])


def _counts(rows: list[CombinedRow]) -> dict[str, int]:
    """How many of the fields each source gave."""
    counts: dict[str, int] = {}
    for row in rows:
        for provider in row.chosen_from:
            counts[provider] = counts.get(provider, 0) + 1
    return counts


def _why_not_used(found: SourcesRead, choose: tuple[str, ...]) -> dict[str, str]:
    """For each source left out, the reason, in a collector's words."""
    reasons: dict[str, str] = {}
    saved = {values.provider for values in found.values if values.mapping}
    for state in found.states:
        if state.status is SourceStatus.NOT_MATCHED:
            reasons[state.provider] = (
                f"Several records at {state.label} could be this."
                if state.provider in choose
                else f"No match at {state.label} yet."
            )
        elif state.status is SourceStatus.UNAVAILABLE:
            reasons[state.provider] = state.message or f"{state.label} did not answer."
        elif state.status is SourceStatus.READ and state.provider not in saved:
            reasons[state.provider] = (
                f"Nothing from {state.label} fits this type's fields."
            )
    return reasons
