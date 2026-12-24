import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.application.link_records import (
    record_on_link,
    remember_mappings,
)
from app.modules.enrichment.application.offered_choices import with_choices
from app.modules.enrichment.application.outline_places import with_outlines
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.type_sources import source_for_item
from app.modules.enrichment.application.undo_store import keep
from app.modules.enrichment.domain.conversion import convert
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    StorageNotAllowedError,
)
from app.modules.enrichment.domain.link_history import Origin
from app.modules.enrichment.domain.new_choices import NewChoice
from app.modules.enrichment.domain.new_fields import NewField
from app.modules.enrichment.domain.places import ChosenPlace, with_places
from app.modules.enrichment.domain.regions import localise
from app.modules.enrichment.domain.review import ItemSnapshot, build_changes
from app.modules.enrichment.domain.undo import LinkUndo, UndoRecord, build_undo

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.area_outlines import AreaOutlines  # noqa: TC001
from app.modules.enrichment.ports.item_fields import ItemFields  # noqa: TC001
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import StaleVersionError, ValidationError
from app.shared_kernel.field_hash import value_hash
from app.shared_kernel.short_lived_store import ShortLivedStore  # noqa: TC001
from app.shared_kernel.three_way import is_empty

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.provider import EnrichedRecord
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class AcceptedField:
    """One source field the person ticked, and the item field it goes to."""

    source_field: str
    target: str


@dataclass(kw_only=True)
class ApplyReviewCommand:
    """Request to write the ticked fields of a record to an item.

    `version` is the item's version from the review, and `mapping` is every choice of
    target the person made, ticked or not, to be remembered for the item's type.
    """

    item_id: uuid.UUID
    provider: str
    external_id: str
    version: datetime
    fields: list[AcceptedField]
    mapping: dict[str, str] = field(default_factory=dict)
    new_fields: list[NewField] = field(default_factory=list)
    new_choices: list[NewChoice] = field(default_factory=list)
    # The match chosen for each source field that names a place without a point.
    places: dict[str, ChosenPlace] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class ApplyResult:
    """The item's new version, and the source fields that were applied."""

    version: datetime
    applied: list[str]
    undo_id: str | None


class ApplyReview(
    CommandHandler[EnrichmentUnitOfWork, ApplyReviewCommand, ApplyResult]
):
    """Write what a person ticked in a review to the item, and remember it.

    The record is fetched again and each value converted afresh, so what is written
    is what the source says now. The item is written first, checked against the
    version the review was made from; then the link keeps a digest of each applied
    value and the type remembers where the fields went. A failure after the item is
    written leaves the item changed and the digests as they were, which a later
    review reads as an edit the person made, so nothing is overwritten by accident.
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
        store: ShortLivedStore,
        outlines: AreaOutlines | None = None,
    ) -> None:
        super().__init__(uow, guard)
        self._outlines = outlines
        self._store = store
        self._registry = registry
        self._settings = settings
        self._item_types = item_types
        self._item_fields = item_fields

    async def _handle(self, command: ApplyReviewCommand, actor: Actor) -> ApplyResult:
        """Check, write the item, record the apply and commit."""
        scope = self.scope(actor)
        item = await self._item_fields.get(command.item_id, scope=scope)
        if item is None:
            raise ItemNotFoundError(f"Item {command.item_id} not found")
        if item.version != command.version:
            raise StaleVersionError("This item has changed since you read it.")
        item = item.with_new_fields(command.new_fields)
        item = await with_choices(item, command.new_choices, self._item_fields, actor)
        if not command.fields:
            raise ValidationError("Tick at least one field to apply.")
        self._check_targets(command, item)
        async with self._uow as repos:
            source = await source_for_item(
                repos, self._item_types, command.item_id, command.provider, scope
            )
            provider = await self._registry.require_enabled(
                self._settings, command.provider
            )
            if not provider.info.storage_allowed:
                msg = f"'{provider.info.label}' does not allow its values to be kept."
                raise StorageNotAllowedError(msg)
            record = localise(
                await provider.fetch(source.kind, command.external_id), item
            )
            record = replace(record, fields=with_places(record.fields, command.places))
            converted, hashes = self._convert(command, item, record)
            converted = await with_outlines(converted, item, self._outlines)
            changes = build_changes(item, converted)
            group = uuid.uuid7()
            written = await self._item_fields.write(
                command.item_id,
                changes,
                expected_version=command.version,
                actor=actor,
                group_id=group,
            )
            chosen = {f.source_field: f.target for f in command.fields}
            unused = {added.key for added in command.new_fields} - set(chosen.values())
            placed = {
                source_field: target
                for source_field, target in {**chosen, **command.mapping}.items()
                if target not in unused
            }
            before = await record_on_link(
                repos,
                command.item_id,
                source,
                record,
                hashes,
                previous_id=command.external_id,
                actor=actor,
                scope=scope,
                placed=placed,
                own=item.own_fields,
                origin=Origin(group_id=group),
            )
            await remember_mappings(
                repos,
                source.type_id,
                {command.provider: placed},
                own=item.own_fields,
                actor=actor,
                scope=scope,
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
        logger.debug("review applied", item_id=command.item_id, count=len(hashes))
        return ApplyResult(
            version=written.version,
            applied=[f.source_field for f in command.fields],
            undo_id=undo_id,
        )

    @staticmethod
    def _check_targets(command: ApplyReviewCommand, item: ItemSnapshot) -> None:
        """Refuse a target the item does not have, or two fields for one target."""
        targets = [f.target for f in command.fields]
        for target in (*targets, *command.mapping.values()):
            if target not in item.fields:
                raise ValidationError(f"The item has no field called '{target}'.")
        if len(set(targets)) != len(targets):
            raise ValidationError("Two fields cannot go to the same place.")

    @staticmethod
    def _convert(
        command: ApplyReviewCommand, item: ItemSnapshot, record: EnrichedRecord
    ) -> tuple[dict[str, object], dict[str, str]]:
        """The value for each target, and the digest of each source field applied."""
        converted: dict[str, object] = {}
        hashes: dict[str, str] = {}
        for accepted in command.fields:
            if accepted.source_field not in record.fields:
                msg = f"The record has no field called '{accepted.source_field}'."
                raise ValidationError(msg)
            info = item.fields[accepted.target]
            value = convert(
                record.fields[accepted.source_field], info.kind, info.options
            )
            if value is None:
                msg = f"'{accepted.source_field}' cannot go to '{accepted.target}'."
                raise ValidationError(msg)
            converted[accepted.target] = value
            hashes[accepted.source_field] = value_hash(value)
        hashes.update(_agreeing(command, item, record, converted, hashes))
        return converted, hashes


def _agreeing(
    command: ApplyReviewCommand,
    item: ItemSnapshot,
    record: EnrichedRecord,
    converted: Mapping[str, object],
    taken: Mapping[str, str],
) -> dict[str, str]:
    """The digest of each other field the record states that the item already holds.

    A value the item has that the source states the same needs no tick to be applied,
    but it is recorded as given by the source, so it shows as a match for that source.
    """
    unused = {added.key for added in command.new_fields} - {
        accepted.target for accepted in command.fields
    }
    agreed: dict[str, str] = {}
    for source_field, target in command.mapping.items():
        if (
            source_field in taken
            or source_field not in record.fields
            or target in unused
        ):
            continue
        info = item.fields[target]
        value = convert(record.fields[source_field], info.kind, info.options)
        held = converted.get(target, item.current(target))
        if (
            value is not None
            and not isinstance(value, list)
            and not is_empty(held)
            and value_hash(held) == value_hash(value)
        ):
            agreed[source_field] = value_hash(value)
    return agreed
