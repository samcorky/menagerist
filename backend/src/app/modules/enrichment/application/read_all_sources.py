"""Reading all of an item type's sources for one item, for a review or an apply."""

from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from app.modules.enrichment.application.side_by_side import side_by_side
from app.modules.enrichment.application.type_sources import own_or_inherited
from app.modules.enrichment.domain.combined_review import SourceValues
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ProviderBusyError,
    ProviderUnavailableError,
    SourceNotUsedError,
    UnknownProviderError,
)
from app.modules.enrichment.domain.places import ChosenPlace, with_places
from app.modules.enrichment.domain.provider import EnrichedRecord
from app.modules.enrichment.domain.regions import localise
from app.modules.enrichment.domain.type_source import TypeSource, field_order
from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider
from app.shared_kernel.errors import NotFoundError, ValidationError

if TYPE_CHECKING:
    import uuid
    from collections.abc import Mapping

    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.review import ItemSnapshot
    from app.modules.enrichment.ports.item_types import ItemTypes
    from app.modules.enrichment.ports.provider_settings import ProviderSettings
    from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
    from app.shared_kernel.content_filter import ContentFilter


class SourceStatus(StrEnum):
    """Whether a source took part in a review, and if not, why."""

    READ = "read"
    NOT_MATCHED = "not_matched"
    OFF = "off"
    UNAVAILABLE = "unavailable"
    # Its terms do not let its values be kept, so there is nothing to choose from it.
    NOT_KEPT = "not_kept"
    # Asked for what was kept, but nothing is kept from it yet, or what was is too old.
    NOT_YET_READ = "not_yet_read"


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
    # When the source gave the record read, for a person to judge how fresh it is.
    read_at: datetime | None = None


@dataclass(frozen=True, kw_only=True)
class ReadSource:
    """A source that was read: how the type uses it, and what it answered."""

    source: TypeSource
    record: EnrichedRecord
    label: str
    # Whether the source's terms let its pictures be kept as the item's own files.
    pictures_saveable: bool
    # The record as the source gave it, before it was made the item's region's, to
    # keep on the item's match.
    fetched: EnrichedRecord


@dataclass(frozen=True, kw_only=True)
class SourcesRead:
    """What reading every source found.

    `states` is every source in the type's order; `read` those that answered, in the
    same order, and `values` what each says, ready to be compared. `given` is, by list
    field, the digest of every entry any of the item's matches has given it.
    """

    states: list[SourceState]
    read: list[ReadSource]
    values: list[SourceValues]
    given: dict[str, set[str]]
    order: dict[str, list[str]]


@dataclass(frozen=True, kw_only=True)
class _Ask:
    """A source ready to be read, with the item's match to it."""

    source: TypeSource
    provider: EnrichmentProvider
    external_id: str
    link: EnrichmentLink | None
    # The record kept on the match, read in place of asking the source.
    kept: EnrichedRecord | None = None


class SourceReader:
    """Reads the sources of an item's type, all at once.

    One that is off, unmatched or cannot be read is left out and says so.
    """

    def __init__(
        self,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        item_types: ItemTypes,
    ) -> None:
        """Initialise with the providers, their switches and the item types."""
        self._registry = registry
        self._settings = settings
        self._item_types = item_types

    async def read(
        self,
        repos: EnrichmentRepos,
        item_id: uuid.UUID,
        *,
        records: Mapping[str, str],
        mappings: Mapping[str, Mapping[str, str]],
        places: Mapping[str, Mapping[str, ChosenPlace]] | None = None,
        scope: ContentFilter,
        item: ItemSnapshot,
        providers: tuple[str, ...] | None = None,
        kept: bool = False,
    ) -> SourcesRead:
        """Read each source that can be, as the release of `item`'s region.

        `providers` reads only those of the type's sources, in the type's order.
        `kept` reads the record kept on each of the item's matches, asking no source;
        one with none kept, or one kept longer than its source's terms allow, is
        left out as not yet read.

        Raises:
            SourceNotUsedError: If the type has no sources, or `records`,
                `mappings` or `providers` name one it does not use.
            ValidationError: If `kept` is asked for with `records`, which only a
                source can give.
        """
        _refuse_kept_with_records(kept=kept, records=records)
        sources = await self._sources(
            repos,
            item_id,
            (*records, *mappings, *(places or {}), *(providers or ())),
            scope,
        )
        if providers is not None:
            sources = [source for source in sources if source.provider in providers]
        links = {
            link.provider: link
            for link in await repos.links.list_for_item(item_id, scope=scope)
        }
        found: dict[str, SourceState] = {}
        asks: list[_Ask] = []
        for source in sources:
            link = links.get(source.provider)
            state = await self._prepare(
                source, link, records.get(source.provider), kept=kept
            )
            if isinstance(state, _Ask):
                asks.append(state)
            else:
                found[source.provider] = state
        answers = await side_by_side(self._fetch(ask) for ask in asks)
        read: list[ReadSource] = []
        values: list[SourceValues] = []
        for ask, record in zip(asks, answers, strict=True):
            provider = ask.source.provider
            if isinstance(record, str):
                found[provider] = _state(
                    ask.source, ask.provider, SourceStatus.UNAVAILABLE, message=record
                )
                continue
            chosen = (places or {}).get(provider, {})
            fetched = record
            record = localise(record, item)
            record = replace(record, fields=with_places(record.fields, chosen))
            # What was applied before only speaks for the record it was applied from.
            linked = ask.link is not None and ask.link.external_id == record.external_id
            found[provider] = _state(
                ask.source,
                ask.provider,
                SourceStatus.READ,
                external_id=record.external_id,
                linked=linked,
                read_at=fetched.read_at,
            )
            read.append(
                ReadSource(
                    source=ask.source,
                    record=record,
                    label=ask.provider.info.label,
                    pictures_saveable=ask.provider.info.pictures_saveable,
                    fetched=fetched,
                )
            )
            values.append(
                SourceValues(
                    provider=provider,
                    record=record.fields,
                    mapping={
                        **ask.source.mapping,
                        **(ask.link.own_mapping if ask.link else {}),
                        **mappings.get(provider, {}),
                    },
                    hashes=ask.link.fields if ask.link is not None and linked else {},
                    names=ask.provider.info.field_names,
                )
            )
        given: dict[str, set[str]] = {}
        for link in links.values():
            for target, keys in link.given.items():
                given.setdefault(target, set()).update(keys)
        return SourcesRead(
            states=[found[source.provider] for source in sources],
            read=read,
            values=values,
            given=given,
            order=field_order(sources),
        )

    async def _sources(
        self,
        repos: EnrichmentRepos,
        item_id: uuid.UUID,
        named: tuple[str, ...],
        scope: ContentFilter,
    ) -> list[TypeSource]:
        """Return the type's sources in order, refusing a choice for any other."""
        item = await self._item_types.of_item(item_id, scope=scope)
        sources = (
            []
            if item is None or item.type is None
            else await own_or_inherited(repos, item.type, scope)
        )
        if not sources:
            raise SourceNotUsedError("This item's type has no sources to enrich from.")
        used = {source.provider for source in sources}
        for provider in named:
            if provider not in used:
                msg = f"This item is not set up to be enriched from '{provider}'."
                raise SourceNotUsedError(msg)
        return sources

    async def _prepare(
        self,
        source: TypeSource,
        link: EnrichmentLink | None,
        chosen: str | None,
        *,
        kept: bool,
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
        if kept and not provider.info.storage_allowed:
            # Nothing is kept of it to read; read live, a person may still apply it.
            return _state(source, provider, SourceStatus.NOT_KEPT)
        external_id = chosen or (link.external_id if link else None)
        if external_id is None:
            return _state(source, provider, SourceStatus.NOT_MATCHED)
        held = link.kept if link is not None else None
        if held is not None and (
            held.external_id != external_id or held.kind != source.kind
        ):
            # Kept of another record than the one read: it speaks for nothing here.
            held = None
        if kept and (held is None or _too_old(link, provider)):
            return _state(source, provider, SourceStatus.NOT_YET_READ)
        return _Ask(
            source=source,
            provider=provider,
            external_id=external_id,
            link=link,
            kept=held if kept else None,
        )

    @staticmethod
    async def _fetch(ask: _Ask) -> EnrichedRecord | str:
        """Return the record, or the sentence saying why it could not be read."""
        if ask.kept is not None:
            return ask.kept
        try:
            return await ask.provider.fetch(ask.source.kind, ask.external_id)
        except (ProviderUnavailableError, ProviderBusyError, NotFoundError) as error:
            return str(error)


def _refuse_kept_with_records(*, kept: bool, records: Mapping[str, str]) -> None:
    """Only the record an item is matched to is kept, so the two cannot be mixed."""
    if kept and records:
        msg = "Only the records an item is matched to are kept; choose either."
        raise ValidationError(msg)


def _too_old(link: EnrichmentLink | None, provider: EnrichmentProvider) -> bool:
    """Whether the record kept on `link` is past what its source's terms allow."""
    return link is not None and link.kept_expired(provider.info.keep_values_for)


def _state(
    source: TypeSource,
    provider: EnrichmentProvider,
    status: SourceStatus,
    *,
    message: str | None = None,
    external_id: str | None = None,
    linked: bool = False,
    read_at: datetime | None = None,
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
        read_at=read_at,
    )
