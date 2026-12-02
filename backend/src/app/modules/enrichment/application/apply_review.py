import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.type_sources import source_for_item
from app.modules.enrichment.application.undo_store import keep
from app.modules.enrichment.domain.conversion import convert
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    StorageNotAllowedError,
)
from app.modules.enrichment.domain.review import ItemSnapshot, build_changes
from app.modules.enrichment.domain.undo import LinkState, UndoRecord, build_undo

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_fields import ItemFields  # noqa: TC001
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import (
    EnrichmentRepos,
    EnrichmentUnitOfWork,
)
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import StaleVersionError, ValidationError
from app.shared_kernel.field_hash import value_hash
from app.shared_kernel.short_lived_store import ShortLivedStore  # noqa: TC001

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.provider import EnrichedRecord
    from app.modules.enrichment.domain.type_source import TypeSource
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter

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
    ) -> None:
        super().__init__(uow, guard)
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
            record = await provider.fetch(source.kind, command.external_id)
            converted, hashes = self._convert(command, item, record)
            changes = build_changes(item, converted)
            written = await self._item_fields.write(
                command.item_id,
                changes,
                expected_version=command.version,
                actor=actor,
            )
            before = await self._record(
                repos, command, source, record, hashes, actor, scope
            )
            await self._uow.commit()
        undo_id = await keep(
            self._store,
            UndoRecord(
                owner_id=actor.id,
                item_id=command.item_id,
                provider=command.provider,
                version=written.version,
                changes=build_undo(item, changes),
                link=before,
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
            value = convert(
                record.fields[accepted.source_field],
                item.fields[accepted.target].kind,
            )
            if value is None:
                msg = f"'{accepted.source_field}' cannot go to '{accepted.target}'."
                raise ValidationError(msg)
            converted[accepted.target] = value
            hashes[accepted.source_field] = value_hash(value)
        return converted, hashes

    async def _record(
        self,
        repos: EnrichmentRepos,
        command: ApplyReviewCommand,
        source: TypeSource,
        record: EnrichedRecord,
        hashes: dict[str, str],
        actor: Actor,
        scope: ContentFilter,
    ) -> LinkState | None:
        """Keep the digests on the link and the mapping on the type's source.

        Returns the link as it was before, or `None` if the apply made it.
        """
        link = await repos.links.get_for_item(
            command.item_id, command.provider, scope=scope
        )
        before = (
            None
            if link is None
            else LinkState(
                kind=link.kind,
                external_id=link.external_id,
                fields=dict(link.fields),
                fetched_at=link.fetched_at,
                identifiers=link.identifiers,
            )
        )
        if link is None:
            made = EnrichmentLink.create(
                actor.id,
                command.item_id,
                command.provider,
                source.kind,
                record.external_id,
                hashes,
            )
            made.know(record.identifiers)
            await repos.links.add(made)
        else:
            link.record_apply(
                source.kind,
                record.external_id,
                hashes,
                previous_id=command.external_id,
            )
            link.know(record.identifiers)
            await repos.links.save(link)
        chosen = {f.source_field: f.target for f in command.fields}
        sources = await repos.type_sources.list_for_type(source.type_id, scope=scope)
        for stored in sources:
            if stored.provider == command.provider:
                stored.remap({**chosen, **command.mapping})
        await repos.type_sources.replace_for_type(
            source.type_id, sources, owner_id=actor.id
        )
        return before
