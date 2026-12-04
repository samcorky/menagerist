"""The same record at the person's other sources, met only through shared ids."""

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Final

from app.modules.enrichment.application.look_up_records import LookupGroup, looked_up
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.domain.errors import (
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.modules.enrichment.domain.record_identifiers import same_kinds
from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.errors import NotFoundError

if TYPE_CHECKING:
    import uuid

    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.provider import Candidate
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

# Once with the record's own ids, and once more with those the others then gave.
_ROUNDS: Final = 2


@dataclass(kw_only=True)
class FindElsewhereQuery:
    """Request for one source's record at the person's other sources."""

    provider: str
    kind: str
    external_id: str


@dataclass(frozen=True, kw_only=True)
class _Target:
    """Another source, and what it calls the record's kind."""

    provider: EnrichmentProvider
    kind: str


class FindElsewhere(
    QueryHandler[EnrichmentRepos, FindElsewhereQuery, list[LookupGroup]]
):
    """Find a record at each other turned-on source, and say which are yours.

    Sources never name each other: every one is asked whether it knows any of the
    record's shared ids. A source that finds nothing is asked once more if the others
    gave ids it had not heard, which is how a source that states many databases' ids
    bridges two that share none. Nothing is guessed from names, created or linked.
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
        self, query: FindElsewhereQuery, actor: Actor
    ) -> list[LookupGroup]:
        """Return a group for each other source that has the record, or failed."""
        enabled = {p.info.key: p for p in await self._registry.enabled(self._settings)}
        own = enabled.get(query.provider)
        if own is None or own.info.kind(query.kind) is None:
            msg = f"No turned-on source offers '{query.kind}' at '{query.provider}'."
            raise NotFoundError(msg)
        page = await own.record(query.kind, query.external_id)
        targets = [
            _Target(provider=other, kind=kind)
            for key, other in enabled.items()
            if key != query.provider
            for kind in [next(filter(other.info.kind, same_kinds(query.kind)), None)]
            if kind is not None
        ]
        answers = await _ask_all(targets, set(page.record.identifiers))
        return await self._groups(targets, answers, actor)

    async def _groups(
        self,
        targets: list[_Target],
        answers: dict[str, list[Candidate] | str],
        actor: Actor,
    ) -> list[LookupGroup]:
        """Words each source's answer, with the person's items and types."""
        scope = self.scope(actor)
        types: dict[tuple[str, str], list[uuid.UUID]] = {}
        for source in await self._repos.type_sources.list_all(scope=scope):
            types.setdefault((source.provider, source.kind), []).append(source.type_id)
        groups = []
        for target in targets:
            info = target.provider.info
            answer = answers.get(info.key)
            if not answer:
                continue
            candidates = [] if isinstance(answer, str) else answer
            records = await looked_up(
                self._repos, info.key, target.kind, candidates, scope
            )
            kind = info.kind(target.kind)
            groups.append(
                LookupGroup(
                    provider=info.key,
                    provider_label=info.label,
                    kind=target.kind,
                    kind_label=kind.label if kind else target.kind,
                    type_ids=tuple(types.get((info.key, target.kind), ())),
                    records=tuple(records),
                    failure=answer if isinstance(answer, str) else None,
                )
            )
        return groups


async def _ask_all(
    targets: list[_Target], known: set[str]
) -> dict[str, list[Candidate] | str]:
    """Each source's records, or why it could not be asked, by source."""
    answers: dict[str, list[Candidate] | str] = {}
    asked: set[str] = set()
    for _ in range(_ROUNDS):
        # Only an id nobody was asked about yet is worth another round.
        if not known - asked:
            break
        asked = set(known)
        waiting = [t for t in targets if not answers.get(t.provider.info.key)]
        results = await asyncio.gather(*(_ask(t, sorted(asked)) for t in waiting))
        for target, result in zip(waiting, results, strict=True):
            answers[target.provider.info.key] = result
            # Several records are not surely this one, so their ids teach nothing.
            if not isinstance(result, str) and len(result) == 1:
                known.update(result[0].identifiers)
    return answers


async def _ask(target: _Target, identifiers: list[str]) -> list[Candidate] | str:
    """The records a source knows by the ids, or why it could not be asked."""
    try:
        return await target.provider.find(target.kind, identifiers)
    except (ProviderUnavailableError, ProviderBusyError) as exc:
        return str(exc)
