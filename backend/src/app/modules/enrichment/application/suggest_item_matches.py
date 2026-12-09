"""Where else an item can be matched, going by the ids it holds."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from app.modules.enrichment.application.ask_by_ids import Target, answer_groups, ask_all
from app.modules.enrichment.application.look_up_records import LookupGroup
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.type_sources import own_or_inherited
from app.modules.enrichment.domain.errors import ItemNotFoundError
from app.modules.enrichment.domain.item_identifiers import identifiers_in
from app.modules.enrichment.domain.record_identifiers import same_kinds

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_fields import ItemValues  # noqa: TC001
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.modules.enrichment.application.ask_by_ids import Answer
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter


@dataclass(kw_only=True)
class SuggestItemMatchesQuery:
    """Request for the records an item could also be matched to."""

    item_id: uuid.UUID


class SuggestItemMatches(
    QueryHandler[EnrichmentRepos, SuggestItemMatchesQuery, list[LookupGroup]]
):
    """Suggest a record at each of the item type's sources the item is not matched at.

    It goes by the shared ids kept with the item's matches and any in its own
    fields, so the sources it is already matched at are not asked again. Every other
    turned-on source may be asked, as one outside the type can supply the id two of
    its sources need to meet, but only the type's sources are suggested. A source
    answering with several records suggests none: which is meant is for the person.
    Nothing is matched here.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_READ)

    def __init__(
        self,
        repos: EnrichmentRepos,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        item_types: ItemTypes,
        item_values: ItemValues,
    ) -> None:
        super().__init__(repos, guard)
        self._registry = registry
        self._settings = settings
        self._item_types = item_types
        self._item_values = item_values

    async def _handle(
        self, query: SuggestItemMatchesQuery, actor: Actor
    ) -> list[LookupGroup]:
        """Return a group for each source with one record to suggest, or a failure."""
        scope = self.scope(actor)
        wanted, answers = await ask_for_item(
            self._repos,
            self._registry,
            self._settings,
            self._item_types,
            self._item_values,
            query.item_id,
            scope,
        )
        groups = await answer_groups(self._repos, wanted, answers, scope)
        return [g for g in groups if g.failure or len(g.records) == 1]


async def ask_for_item(
    repos: EnrichmentRepos,
    registry: ProviderRegistry,
    settings: ProviderSettings,
    item_types: ItemTypes,
    item_values: ItemValues,
    item_id: uuid.UUID,
    scope: ContentFilter,
) -> tuple[list[Target], dict[str, Answer]]:
    """The item type's sources the item is not linked at, and what each answered.

    The ids are those kept with the item's links and any its own fields hold.
    Nothing is asked when there is no such source or no id to ask by. Records the
    person ruled out for the item are left out of the answers.

    Raises:
        ItemNotFoundError: If the item cannot be seen.
    """
    item = await item_types.of_item(item_id, scope=scope)
    if item is None:
        raise ItemNotFoundError(f"Item {item_id} not found")
    if item.type is None:
        return [], {}
    enabled = {p.info.key: p for p in await registry.enabled(settings)}
    links = await repos.links.list_for_item(item_id, scope=scope)
    linked = {link.provider for link in links}
    wanted = [
        Target(provider=enabled[source.provider], kind=source.kind)
        for source in await own_or_inherited(repos, item.type, scope)
        if source.provider in enabled
        and source.provider not in linked
        and enabled[source.provider].info.kind(source.kind)
    ]
    known = {identifier for link in links for identifier in link.identifiers}
    if wanted and (values := await item_values.get(item_id, scope=scope)):
        known.update(identifiers_in(values))
    if not wanted or not known:
        return [], {}
    taken = linked | {target.provider.info.key for target in wanted}
    kinds = [link.kind for link in links] + [target.kind for target in wanted]
    answers = await ask_all([*wanted, *_bridges(enabled, taken, kinds)], known)
    ruled_out = {
        (r.provider, r.external_id)
        for r in await repos.rejections.list_for_item(item_id, scope=scope)
    }
    # A record the person ruled out is never offered, nor matched, again.
    return wanted, {
        key: answer
        if isinstance(answer, str)
        else [c for c in answer if (key, c.external_id) not in ruled_out]
        for key, answer in answers.items()
    }


def _bridges(
    enabled: dict[str, EnrichmentProvider],
    taken: set[str],
    of: list[str],
) -> list[Target]:
    """The other sources of the same sort of record, asked only for their ids."""
    kinds = [name for kind in of for name in same_kinds(kind)]
    return [
        Target(provider=provider, kind=kind)
        for key, provider in enabled.items()
        if key not in taken
        for kind in [next(filter(provider.info.kind, kinds), None)]
        if kind is not None
    ]
