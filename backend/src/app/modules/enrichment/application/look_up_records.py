import asyncio
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Final

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.domain.errors import (
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.modules.enrichment.domain.provider import Candidate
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
# A few of the best records of each kind: a lookup is for finding the one, not browsing.
RESULTS_PER_KIND: Final = 5


@dataclass(kw_only=True)
class LookUpRecordsQuery:
    """Request to look for records at the sources the person's types use."""

    text: str


@dataclass(frozen=True, kw_only=True)
class LookedUpRecord:
    """A record a source offered, and the items already matched to it."""

    candidate: Candidate
    item_ids: tuple[uuid.UUID, ...]


@dataclass(frozen=True, kw_only=True)
class LookupGroup:
    """What one source offered for one kind of record, and which types use it.

    `failure` says why the source gave nothing, when it could not be asked; the other
    groups are still answered.
    """

    provider: str
    provider_label: str
    kind: str
    kind_label: str
    type_ids: tuple[uuid.UUID, ...]
    records: tuple[LookedUpRecord, ...]
    failure: str | None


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
        targets = await self._targets(scope)
        # The sources are asked together; the database is read one thing at a time.
        asked = await asyncio.gather(*(_ask(target, text) for target in targets))
        return [
            await self._group(target, outcome, scope)
            for target, outcome in zip(targets, asked, strict=True)
        ]

    async def _targets(self, scope: ContentFilter) -> list[_Target]:
        """The source and kind pairs to ask, in the order the types list them."""
        enabled = {p.info.key: p for p in await self._registry.enabled(self._settings)}
        types_using: dict[tuple[str, str], list[uuid.UUID]] = {}
        for source in await self._repos.type_sources.list_all(scope=scope):
            provider = enabled.get(source.provider)
            if provider is None or provider.info.kind(source.kind) is None:
                continue
            types_using.setdefault((source.provider, source.kind), []).append(
                source.type_id
            )
        return [
            _Target(provider=enabled[key], kind=kind, type_ids=tuple(type_ids))
            for (key, kind), type_ids in types_using.items()
        ]

    async def _group(
        self, target: _Target, outcome: list[Candidate] | str, scope: ContentFilter
    ) -> LookupGroup:
        """Words an answer, or why there was none, with the items already matched."""
        info = target.provider.info
        kind = info.kind(target.kind)
        candidates = [] if isinstance(outcome, str) else outcome
        # One read for the whole group, however many records it offers.
        matched = await self._repos.links.list_for_records(
            info.key, [c.external_id for c in candidates], scope=scope
        )
        records = [
            LookedUpRecord(
                candidate=candidate,
                item_ids=tuple(
                    link.item_id for link in matched.get(candidate.external_id, [])
                ),
            )
            for candidate in candidates
        ]
        return LookupGroup(
            provider=info.key,
            provider_label=info.label,
            kind=target.kind,
            kind_label=kind.label if kind else target.kind,
            type_ids=target.type_ids,
            records=tuple(records),
            failure=outcome if isinstance(outcome, str) else None,
        )


async def _ask(target: _Target, text: str) -> list[Candidate] | str:
    """The records a source offers, or the reason it could not be asked."""
    try:
        return await target.provider.search(target.kind, text, limit=RESULTS_PER_KIND)
    except (ProviderUnavailableError, ProviderBusyError) as exc:
        return str(exc)
