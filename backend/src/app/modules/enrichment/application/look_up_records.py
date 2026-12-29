import asyncio
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Final

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.side_by_side import side_by_side
from app.modules.enrichment.domain.errors import (
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.modules.enrichment.domain.provider import Candidate
from app.modules.enrichment.domain.record_identifiers import same_thing, works
from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter

MAX_TEXT_LENGTH: Final = 200
# Each source and kind asked is a request to an outside service, so a lookup names few;
# this leaves room for every kind the sources offer (the Sources page asks for all).
# A test counts the wired sources' kinds against it.
MAX_KINDS: Final = 40
# A few of the best records of each kind; the rest of a kind is a list of its own.
RESULTS_PER_KIND: Final = 5
# How many sources a lookup asks at once. Each uses the database as it goes, so asking
# them all together could fill the connection pool and hold up everything else.
MAX_ASKED_TOGETHER: Final = 4


@dataclass(frozen=True, kw_only=True)
class KindToAsk:
    """A kind of record at a source, asked for by name."""

    provider: str
    kind: str


@dataclass(kw_only=True)
class LookUpRecordsQuery:
    """Request to look for records at the sources the person's types use.

    `kinds` names the source and kind pairs to ask instead, so a person can also look at
    kinds none of their types use (the people at TMDB, say); each result then says which
    types could take it, and there may be none. Without it, the kinds the types use.
    """

    text: str
    kinds: tuple[KindToAsk, ...] | None = None


@dataclass(frozen=True, kw_only=True)
class LookedUpRecord:
    """A record a source offered, and the items already matched to it.

    `edition_item_ids` are items holding another edition of the same work: the record
    is not theirs (each edition is its own copy), but the person has the book.
    `agrees` says which other sources offer a record sharing an id with this one, when
    any do, such as "Wikidata agrees: IMDb nm1".
    """

    candidate: Candidate
    item_ids: tuple[uuid.UUID, ...]
    edition_item_ids: tuple[uuid.UUID, ...] = ()
    agrees: str = ""


@dataclass(frozen=True, kw_only=True)
class LookupGroup:
    """What one source offered for one kind of record, and which types use it.

    `failure` says why the source gave nothing, when it could not be asked; the other
    groups are still answered. `has_more` says the source has more records of the kind
    than these, which the list of that kind pages through.
    """

    provider: str
    provider_label: str
    kind: str
    kind_label: str
    type_ids: tuple[uuid.UUID, ...]
    records: tuple[LookedUpRecord, ...]
    failure: str | None
    has_more: bool = False


@dataclass(frozen=True, kw_only=True)
class _Target:
    """One source and kind to ask, and the types that use them."""

    provider: EnrichmentProvider
    kind: str
    type_ids: tuple[uuid.UUID, ...]


class LookUpRecords(
    QueryHandler[EnrichmentRepos, LookUpRecordsQuery, list[LookupGroup]]
):
    """Look for records across the sources the person's item types are set up for.

    Nothing is created or linked: it is a way to find what a source has, and then
    either open an item already matched to a record or start one. Only a source that is
    turned on and a kind some type of the person uses is asked, so a lookup never asks
    for kinds there is nowhere to put. A source that cannot be reached is reported in
    its own group, not as a failure of the whole lookup.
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
        self, query: LookUpRecordsQuery, actor: Actor
    ) -> list[LookupGroup]:
        """Return one group for each source and kind the person's types use."""
        scope = self.scope(actor)
        text = query.text.strip()[:MAX_TEXT_LENGTH]
        if not text:
            raise ValidationError("Enter something to look up.")
        if query.kinds is not None and len(set(query.kinds)) > MAX_KINDS:
            msg = f"Look in at most {MAX_KINDS} kinds of record at a time."
            raise ValidationError(msg)
        targets = await self._targets(scope, query.kinds)
        # The sources are asked together, a few at a time (`MAX_ASKED_TOGETHER`): each
        # one reads and writes the database as it goes, and a lookup that asked every
        # source and kind at once could take every pooled connection. The database
        # is read one thing at a time.
        room = asyncio.Semaphore(MAX_ASKED_TOGETHER)
        asked = await side_by_side(_ask(target, text, room) for target in targets)
        return [
            await self._group(target, outcome, scope)
            for target, outcome in zip(targets, asked, strict=True)
        ]

    async def _targets(
        self, scope: ContentFilter, asked: tuple[KindToAsk, ...] | None
    ) -> list[_Target]:
        """The source and kind pairs to ask: those named, else those the types use."""
        enabled = {p.info.key: p for p in await self._registry.enabled(self._settings)}
        types_using: dict[tuple[str, str], list[uuid.UUID]] = {}
        for source in await self._repos.type_sources.list_all(scope=scope):
            provider = enabled.get(source.provider)
            if provider is None or provider.info.kind(source.kind) is None:
                continue
            types_using.setdefault((source.provider, source.kind), []).append(
                source.type_id
            )
        if asked is None:
            pairs = list(types_using)
        else:
            # A name that is not a turned-on source's kind is left out.
            pairs = [
                (named.provider, named.kind)
                for named in dict.fromkeys(asked)
                if (provider := enabled.get(named.provider)) is not None
                and provider.info.kind(named.kind) is not None
            ]
        return [
            _Target(
                provider=enabled[key],
                kind=kind,
                type_ids=tuple(types_using.get((key, kind), ())),
            )
            for key, kind in pairs
        ]

    async def _group(
        self,
        target: _Target,
        outcome: list[Candidate] | str,
        scope: ContentFilter,
    ) -> LookupGroup:
        """Words an answer, or why there was none, with the items already matched."""
        info = target.provider.info
        kind = info.kind(target.kind)
        # One more than is shown was asked for, to tell the end from a full group.
        found = [] if isinstance(outcome, str) else outcome
        candidates = found[:RESULTS_PER_KIND]
        # Two reads for the whole group, however many records it offers.
        records = await looked_up(self._repos, info.key, target.kind, candidates, scope)
        return LookupGroup(
            provider=info.key,
            provider_label=info.label,
            kind=target.kind,
            kind_label=kind.label if kind else target.kind,
            type_ids=target.type_ids,
            records=tuple(records),
            failure=outcome if isinstance(outcome, str) else None,
            has_more=len(found) > RESULTS_PER_KIND,
        )


async def matched_items(
    repos: EnrichmentRepos,
    provider: str,
    kind: str,
    candidates: list[Candidate],
    scope: ContentFilter,
) -> dict[str, tuple[uuid.UUID, ...]]:
    """The person's items for each record: matched to it, then sharing an id with it.

    Records are all of `kind`: a source may number each kind on its own, so a match to
    another kind's record of the same number is not a match to this one.

    Two reads whatever the number of records: the matches to these records at their
    own source, then the matches anywhere that share an identifier with one (an
    ISBN, an IMDb or Wikidata id), so a film matched at TMDB is known when its record
    turns up at another source. Each item is listed once, its own source's first.
    """
    same = await repos.links.list_for_records(
        provider, [c.external_id for c in candidates], scope=scope
    )
    shared = await repos.links.list_for_identifiers(
        [i for c in candidates for i in same_thing(c.identifiers)], scope=scope
    )
    found: dict[str, tuple[uuid.UUID, ...]] = {}
    for candidate in candidates:
        items = [
            link.item_id
            for link in same.get(candidate.external_id, [])
            if link.kind == kind
        ]
        items += [
            link.item_id
            for identifier in same_thing(candidate.identifiers)
            for link in shared.get(identifier, [])
        ]
        found[candidate.external_id] = tuple(dict.fromkeys(items))
    return found


async def looked_up(
    repos: EnrichmentRepos,
    provider: str,
    kind: str,
    candidates: list[Candidate],
    scope: ContentFilter,
) -> list[LookedUpRecord]:
    """Each record with the person's items matched to it and those with other editions.

    One read more than `matched_items`, and only when a record names a work.
    """
    matched = await matched_items(repos, provider, kind, candidates, scope)
    wanted = [w for c in candidates for w in works(c.identifiers)]
    editions = (
        await repos.links.list_for_identifiers(wanted, scope=scope) if wanted else {}
    )
    found: list[LookedUpRecord] = []
    for candidate in candidates:
        mine = matched[candidate.external_id]
        others = [
            link.item_id
            for work in works(candidate.identifiers)
            for link in editions.get(work, [])
            if link.item_id not in mine
        ]
        found.append(
            LookedUpRecord(
                candidate=candidate,
                item_ids=mine,
                edition_item_ids=tuple(dict.fromkeys(others)),
            )
        )
    return found


async def _ask(
    target: _Target, text: str, room: asyncio.Semaphore
) -> list[Candidate] | str:
    """The records a source offers, one past those shown, or why it was not asked."""
    async with room:
        try:
            return await target.provider.search(
                target.kind, text, limit=RESULTS_PER_KIND + 1
            )
        except (ProviderUnavailableError, ProviderBusyError) as exc:
            return str(exc)
