"""The same record at the person's other sources, met only through shared ids."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.enrichment.application.ask_by_ids import Target, answer_groups, ask_all
from app.modules.enrichment.application.look_up_records import LookupGroup
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.domain.record_identifiers import same_kinds

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.errors import NotFoundError

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor


@dataclass(kw_only=True)
class FindElsewhereQuery:
    """Request for one source's record at the person's other sources."""

    provider: str
    kind: str
    external_id: str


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
            Target(provider=other, kind=kind)
            for key, other in enabled.items()
            if key != query.provider
            for kind in [next(filter(other.info.kind, same_kinds(query.kind)), None)]
            if kind is not None
        ]
        answers = await ask_all(targets, set(page.record.identifiers))
        return await answer_groups(self._repos, targets, answers, self.scope(actor))
