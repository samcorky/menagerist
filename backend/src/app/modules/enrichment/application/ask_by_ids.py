"""Asking several sources what they know by a record's shared ids."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from app.modules.enrichment.application.look_up_records import LookupGroup, looked_up
from app.modules.enrichment.application.side_by_side import side_by_side
from app.modules.enrichment.domain.errors import (
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider

if TYPE_CHECKING:
    import uuid

    from app.modules.enrichment.domain.provider import Candidate
    from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
    from app.shared_kernel.content_filter import ContentFilter

# Once with the ids already known, and once more with those the others then gave.
_ROUNDS: Final = 2

# A source's records, or the sentence saying why it could not be asked.
type Answer = list[Candidate] | str


class Busy(str):
    """The sentence of a source that could not be asked yet, and for how long."""

    __slots__ = ("retry_after",)

    retry_after: int | None

    def __new__(cls, message: str, retry_after: int | None) -> Busy:
        """Word the refusal, keeping the wait beside it."""
        made = super().__new__(cls, message)
        made.retry_after = retry_after
        return made


@dataclass(frozen=True, kw_only=True)
class Target:
    """A source to ask, and what it calls the kind of record wanted."""

    provider: EnrichmentProvider
    kind: str


async def ask_all(targets: list[Target], known: set[str]) -> dict[str, Answer]:
    """Each source's answer, by source.

    A source that finds nothing is asked once more if the others gave ids it had not
    heard, which is how a source stating many databases' ids bridges two that share
    none.
    """
    answers: dict[str, Answer] = {}
    known, asked = set(known), set[str]()
    for _ in range(_ROUNDS):
        # Only an id nobody was asked about yet is worth another round.
        if not known - asked:
            break
        asked = set(known)
        waiting = [t for t in targets if not answers.get(t.provider.info.key)]
        results = await side_by_side(_ask(t, sorted(asked)) for t in waiting)
        for target, result in zip(waiting, results, strict=True):
            answers[target.provider.info.key] = result
            # Several records are not surely this one, so their ids teach nothing.
            if not isinstance(result, str) and len(result) == 1:
                known.update(result[0].identifiers)
    return answers


async def answer_groups(
    repos: EnrichmentRepos,
    targets: list[Target],
    answers: dict[str, Answer],
    scope: ContentFilter,
) -> list[LookupGroup]:
    """Each source that had something to say, with the person's items and types."""
    types: dict[tuple[str, str], list[uuid.UUID]] = {}
    for source in await repos.type_sources.list_all(scope=scope):
        types.setdefault((source.provider, source.kind), []).append(source.type_id)
    groups = []
    for target in targets:
        info = target.provider.info
        answer = answers.get(info.key)
        if not answer:
            continue
        candidates = [] if isinstance(answer, str) else answer
        records = await looked_up(repos, info.key, target.kind, candidates, scope)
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


async def _ask(target: Target, identifiers: list[str]) -> Answer:
    """The records a source knows by the ids, or why it could not be asked."""
    try:
        return await target.provider.find(target.kind, identifiers)
    except ProviderBusyError as exc:
        return Busy(str(exc), exc.retry_after)
    except ProviderUnavailableError as exc:
        return str(exc)
