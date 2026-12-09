"""Records at a person's sources that share an item's name, for the person to judge."""

import asyncio
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Final

from app.modules.enrichment.application.ask_by_ids import (
    Answer,
    Busy,
    Target,
    answer_groups,
)
from app.modules.enrichment.application.candidate_identifiers import with_identifiers
from app.modules.enrichment.application.look_up_records import LookupGroup
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.type_sources import own_or_inherited
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.modules.enrichment.domain.name_match import contradicts

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

MAX_TEXT_LENGTH: Final = 200
# A person judges a few records, not a page of them.
MAX_RECORDS: Final = 3


@dataclass(kw_only=True)
class FindPossibleMatchesQuery:
    """Request for the records that may be the item, found by its name."""

    item_id: uuid.UUID
    text: str


class FindPossibleMatches(
    QueryHandler[EnrichmentRepos, FindPossibleMatchesQuery, list[LookupGroup]]
):
    """Search each of the type's sources the item is not matched at, by the name.

    These are the matches a name alone cannot settle, so nothing is linked: the
    person judges each. Records ruled out for the item are left out, and so are those
    stating an id that contradicts the item's matches. A source with no record to
    judge is left out, and one that cannot be asked gives its failure. It is asked
    on request only, as it sends each source a search.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_READ)

    def __init__(
        self,
        repos: EnrichmentRepos,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        item_types: ItemTypes,
    ) -> None:
        super().__init__(repos, guard)
        self._registry = registry
        self._settings = settings
        self._item_types = item_types

    async def _handle(
        self, query: FindPossibleMatchesQuery, actor: Actor
    ) -> list[LookupGroup]:
        """Return a group for each source with a record to judge, or a failure."""
        scope = self.scope(actor)
        text = query.text.strip()[:MAX_TEXT_LENGTH]
        if not text:
            raise ValidationError("Enter something to search for.")
        item = await self._item_types.of_item(query.item_id, scope=scope)
        if item is None:
            raise ItemNotFoundError(f"Item {query.item_id} not found")
        if item.type is None:
            return []
        links = await self._repos.links.list_for_item(query.item_id, scope=scope)
        linked = {link.provider for link in links}
        known = {identifier for link in links for identifier in link.identifiers}
        ruled_out = {
            (r.provider, r.external_id)
            for r in await self._repos.rejections.list_for_item(
                query.item_id, scope=scope
            )
        }
        enabled = {p.info.key: p for p in await self._registry.enabled(self._settings)}
        targets = [
            Target(provider=enabled[source.provider], kind=source.kind)
            for source in await own_or_inherited(self._repos, item.type, scope)
            if source.provider in enabled
            and source.provider not in linked
            and enabled[source.provider].info.kind(source.kind)
        ]
        found = await asyncio.gather(*(_search(target, text) for target in targets))
        answers: dict[str, Answer] = {}
        for target, answer in zip(targets, found, strict=True):
            key = target.provider.info.key
            if isinstance(answer, str):
                answers[key] = answer
                continue
            kept = [c for c in answer if (key, c.external_id) not in ruled_out]
            read = await with_identifiers(target.provider, target.kind, kept, known)
            answers[key] = [c for c in read if not contradicts(c, known)][:MAX_RECORDS]
        return await answer_groups(self._repos, targets, answers, scope)


async def _search(target: Target, text: str) -> Answer:
    """What the source finds for the text, or why it could not be asked."""
    try:
        return await target.provider.search(target.kind, text, limit=MAX_RECORDS * 2)
    except ProviderBusyError as exc:
        return Busy(str(exc), exc.retry_after)
    except ProviderUnavailableError as exc:
        return str(exc)
