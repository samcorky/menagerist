import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Final

from app.modules.enrichment.application.item_candidates import ItemCandidates
from app.modules.enrichment.application.look_up_records import matched_items
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.type_sources import kind_for_item
from app.modules.enrichment.domain.provider import Candidate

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
# How many records one page of results holds; "Show more" asks for the next page.
PAGE_SIZE: Final = 10


@dataclass(kw_only=True)
class SearchCandidatesQuery:
    """Request to find records at a source that could be the item."""

    item_id: uuid.UUID
    provider: str
    text: str
    offset: int = 0


@dataclass(frozen=True, kw_only=True)
class FoundCandidate:
    """A result, with how many of the person's other items are matched to it."""

    candidate: Candidate
    other_items: int


@dataclass(frozen=True, kw_only=True)
class CandidatePage:
    """One page of results, and whether the source has more after it."""

    records: list[FoundCandidate]
    has_more: bool


class SearchCandidates(
    QueryHandler[EnrichmentRepos, SearchCandidatesQuery, CandidatePage]
):
    """Search a source for the item, in the kind of record its type is set to use.

    The source must be turned on and the item type set up for it. Blank text makes no
    request; long text is cut, as the sources cap it themselves. Each result says how
    many other items of the person's are already matched to it: two copies of one book
    are fine, but an accidental duplicate is worth a flag. What may be offered is
    decided as on the item page (`ItemCandidates`): a record ruled out for the item,
    or stating an id that contradicts its links, is left out.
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
        self, query: SearchCandidatesQuery, actor: Actor
    ) -> CandidatePage:
        """Return a page of the candidates the source offers, best first."""
        scope = self.scope(actor)
        text = query.text.strip()[:MAX_TEXT_LENGTH]
        if not text:
            raise ValidationError("Enter something to search for.")
        kind = await kind_for_item(
            self._repos, self._item_types, query.item_id, query.provider, scope
        )
        provider = await self._registry.require_enabled(self._settings, query.provider)
        # One more than a page is asked for, to tell the end from a full page.
        found = await provider.search(
            kind, text, limit=PAGE_SIZE + 1, offset=max(query.offset, 0)
        )
        context = await ItemCandidates.load(self._repos, query.item_id, scope)
        page = (await context.offerable(provider, kind, found))[:PAGE_SIZE]
        matched = await matched_items(self._repos, query.provider, kind, page, scope)
        return CandidatePage(
            records=[
                FoundCandidate(
                    candidate=candidate,
                    other_items=sum(
                        1
                        for item_id in matched[candidate.external_id]
                        if item_id != query.item_id
                    ),
                )
                for candidate in page
            ],
            has_more=len(found) > PAGE_SIZE,
        )
