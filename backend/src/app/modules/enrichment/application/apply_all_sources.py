"""Writing the choices made in one review of all of an item's sources."""

import uuid
from dataclasses import dataclass, field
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
from app.modules.enrichment.application.read_all_sources import SourceReader
from app.modules.enrichment.application.save_source_picture import (
    SaveSourcePicture,
    SaveSourcePictureCommand,
)
from app.modules.enrichment.application.undo_store import keep
from app.modules.enrichment.domain.combined_review import CombinedRow, combine
from app.modules.enrichment.domain.contributions import Contribution, contributions
from app.modules.enrichment.domain.errors import ItemNotFoundError
from app.modules.enrichment.domain.link_history import Origin
from app.modules.enrichment.domain.new_choices import NewChoice
from app.modules.enrichment.domain.new_fields import NewField
from app.modules.enrichment.domain.places import ChosenPlace
from app.modules.enrichment.domain.review import build_changes
from app.modules.enrichment.domain.undo import LinkUndo, UndoRecord, build_undo

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.area_outlines import AreaOutlines  # noqa: TC001
from app.modules.enrichment.ports.item_fields import ItemFields  # noqa: TC001
from app.modules.enrichment.ports.item_pictures import ItemPictures  # noqa: TC001
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import (
    ConflictError,
    NotFoundError,
    StaleVersionError,
    TooManyRequestsError,
    UnavailableError,
    ValidationError,
)
from app.shared_kernel.short_lived_store import ShortLivedStore  # noqa: TC001

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.modules.enrichment.application.read_all_sources import SourcesRead
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter

logger = structlog.get_logger()


@dataclass(kw_only=True)
class AcceptedValue:
    """One item field the person ticked, and the source whose value they took.

    A list takes the merged entries of every source, so it names none.
    """

    target: str
    provider: str | None = None


@dataclass(kw_only=True)
class AcceptedPicture:
    """One source picture the person ticked, to be kept as one of the item's files.

    `as_cover` makes it the item's cover, replacing any the item has.
    """

    provider: str
    ref: str
    as_cover: bool = False


@dataclass(kw_only=True)
class ApplyAllSourcesCommand:
    """Request to write the choices made in a review of all of an item's sources.

    `version`, `records` and `mappings` are as the review was asked for.
    """

    item_id: uuid.UUID
    version: datetime
    fields: list[AcceptedValue]
    records: dict[str, str] = field(default_factory=dict)
    mappings: dict[str, dict[str, str]] = field(default_factory=dict)
    # The match chosen for a named place, by provider and then by source field.
    places: dict[str, dict[str, ChosenPlace]] = field(default_factory=dict)
    new_fields: list[NewField] = field(default_factory=list)
    new_choices: list[NewChoice] = field(default_factory=list)
    pictures: list[AcceptedPicture] = field(default_factory=list)
    # The fill run this write belongs to, so the item's history groups it with the rest.
    run_id: uuid.UUID | None = None


@dataclass(frozen=True, kw_only=True)
class ApplyAllSourcesResult:
    """The item's new version, and what was written.

    `pictures` is how many pictures were kept; `problems` says, for each one that could
    not be, why. The fields are written even when a picture is not.
    """

    version: datetime
    applied: list[str]
    undo_id: str | None
    pictures: int = 0
    problems: list[str] = field(default_factory=list)


class ApplyAllSources(
    CommandHandler[EnrichmentUnitOfWork, ApplyAllSourcesCommand, ApplyAllSourcesResult]
):
    """Write what a person picked from all the sources to the item, in one go.

    The sources are read again and compared afresh, so what is written is what they
    say now. The item is written once, checked against the version the review was made
    from. Each source then matched keeps a digest of what it gave and every list entry
    it has given, the type remembers where its fields went, and one undo puts the item
    and every match back. Ticked pictures are kept as the item's files afterwards, one
    at a time, so one that is too large or of the wrong kind is reported without
    stopping the rest, and the undo deletes them.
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
        pictures: ItemPictures,
        save_picture: SaveSourcePicture,
        outlines: AreaOutlines | None = None,
    ) -> None:
        super().__init__(uow, guard)
        self._outlines = outlines
        self._reader = SourceReader(registry, settings, item_types)
        self._item_fields = item_fields
        self._store = store
        self._pictures = pictures
        self._save_picture = save_picture

    async def _handle(
        self, command: ApplyAllSourcesCommand, actor: Actor
    ) -> ApplyAllSourcesResult:
        """Read, write the item, record what each source gave and commit."""
        scope = self.scope(actor)
        item = await self._item_fields.get(command.item_id, scope=scope)
        if item is None:
            raise ItemNotFoundError(f"Item {command.item_id} not found")
        if item.version != command.version:
            raise StaleVersionError("This item has changed since you read it.")
        item = item.with_new_fields(command.new_fields)
        item = await with_choices(item, command.new_choices, self._item_fields, actor)
        targets = [accepted.target for accepted in command.fields]
        if not targets and not command.pictures:
            raise ValidationError("Tick at least one field or picture to apply.")
        if len(set(targets)) != len(targets):
            raise ValidationError("Each field can only be filled once.")
        async with self._uow as repos:
            found = await self._reader.read(
                repos,
                command.item_id,
                records=command.records,
                mappings=command.mappings,
                places=command.places,
                scope=scope,
                item=item,
            )
            rows = combine(
                found.values, item, given=found.given, order=found.order
            ).rows
            values = self._values(command, {row.target: row for row in rows})
            values = await with_outlines(values, item, self._outlines)
            changes = build_changes(item, values)
            version = command.version
            # An apply by hand is one group in the history, to be undone together; a
            # run's items are grouped by the run.
            group = None if command.run_id is not None else uuid.uuid7()
            if values:
                written = await self._item_fields.write(
                    command.item_id,
                    changes,
                    expected_version=command.version,
                    actor=actor,
                    run_id=command.run_id,
                    group_id=group,
                )
                version = written.version
            gave = contributions(rows, values)
            unused = {added.key for added in command.new_fields} - set(targets)
            links = await self._record(
                repos,
                command,
                found,
                gave,
                item.own_fields,
                unused,
                actor,
                scope,
                group,
            )
            await self._uow.commit()
        files, problems = await self._keep_pictures(command, actor, group)
        if files:
            # Attaching files may move the item's version, which the undo has to match.
            current = await self._item_fields.get(command.item_id, scope=scope)
            version = current.version if current is not None else version
        undo_id = await keep(
            self._store,
            UndoRecord(
                owner_id=actor.id,
                item_id=command.item_id,
                version=version,
                changes=build_undo(item, changes),
                links=links,
                files=tuple(files),
            ),
        )
        logger.debug(
            "sources applied",
            item_id=command.item_id,
            count=len(targets),
            pictures=len(files),
        )
        return ApplyAllSourcesResult(
            version=version,
            applied=targets,
            undo_id=undo_id,
            pictures=len(files),
            problems=problems,
        )

    async def _keep_pictures(
        self,
        command: ApplyAllSourcesCommand,
        actor: Actor,
        group: uuid.UUID | None,
    ) -> tuple[list[uuid.UUID], list[str]]:
        """Keep each ticked picture, returning the new files and why any was not kept.

        A picture the item already holds is left alone.
        """
        if not command.pictures:
            return [], []
        held = (await self._pictures.held(actor, command.item_id)).from_sources
        files: list[uuid.UUID] = []
        problems: list[str] = []
        for picture in command.pictures:
            if (picture.provider, picture.ref) in held:
                continue
            try:
                file_id = await self._save_picture.handle(
                    SaveSourcePictureCommand(
                        item_id=command.item_id,
                        provider=picture.provider,
                        ref=picture.ref,
                        field_key=None,
                        as_cover=picture.as_cover,
                        group_id=group,
                    ),
                    actor,
                )
            except (
                NotFoundError,
                ConflictError,
                ValidationError,
                UnavailableError,
                TooManyRequestsError,
            ) as error:
                problems.append(f"{picture.provider}: {error}")
                continue
            files.append(file_id)
        return files, problems

    @staticmethod
    def _values(
        command: ApplyAllSourcesCommand, rows: Mapping[str, CombinedRow]
    ) -> dict[str, object]:
        """Return the value for each field picked, from the sources as they are now."""
        values: dict[str, object] = {}
        for accepted in command.fields:
            row = rows.get(accepted.target)
            if row is None:
                msg = f"Now no source offers a value for '{accepted.target}'."
                raise ValidationError(msg)
            if accepted.provider is None and isinstance(row.proposed, list):
                values[accepted.target] = row.proposed
                continue
            for offer in row.offers:
                if offer.provider == accepted.provider:
                    values[accepted.target] = offer.value
                    break
            else:
                msg = f"That source does not offer '{accepted.target}' now."
                raise ValidationError(msg)
        return values

    @staticmethod
    async def _record(
        repos: EnrichmentRepos,
        command: ApplyAllSourcesCommand,
        found: SourcesRead,
        gave: Mapping[str, Contribution],
        own: frozenset[str],
        unused: set[str],
        actor: Actor,
        scope: ContentFilter,
        group: uuid.UUID | None,
    ) -> tuple[LinkUndo, ...]:
        """Keep on each match what its source gave, and remember the mappings.

        A source is matched if it gave something or the person chose its record.
        """
        links: list[LinkUndo] = []
        mappings: dict[uuid.UUID, dict[str, dict[str, str]]] = {}
        for read in found.read:
            provider = read.source.provider
            if provider not in gave and provider not in command.records:
                continue
            contributed = gave.get(provider, Contribution())
            chosen = {**contributed.mapping, **command.mappings.get(provider, {})}
            placed = {k: v for k, v in chosen.items() if v not in unused}
            before = await record_on_link(
                repos,
                command.item_id,
                read.source,
                read.record,
                contributed.hashes,
                previous_id=command.records.get(provider, read.record.external_id),
                actor=actor,
                scope=scope,
                given=contributed.given,
                placed=placed,
                own=own,
                origin=Origin(run_id=command.run_id, group_id=group),
            )
            links.append(LinkUndo(provider=provider, before=before))
            mappings.setdefault(read.source.type_id, {})[provider] = placed
        for type_id, by_provider in mappings.items():
            await remember_mappings(
                repos, type_id, by_provider, own=own, actor=actor, scope=scope
            )
        return tuple(links)
