import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Final

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.type_sources import kind_for_item

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.domain.provider import Candidate
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

MAX_TEXT_LENGTH: Final = 200


@dataclass(kw_only=True)
class SearchCandidatesQuery:
    """Request to find records at a source that could be the item."""

    item_id: uuid.UUID
    provider: str
    text: str


class SearchCandidates(
    QueryHandler[EnrichmentRepos, SearchCandidatesQuery, list["Candidate"]]
):
    """Search a source for the item, in the kind of record its type is set to use.

    The source must be turned on and the item type set up for it. Blank text makes no
    request; long text is cut, as the sources cap it themselves.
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
    ) -> list[Candidate]:
        """Return the candidates the source offers, best first."""
        scope = self.scope(actor)
        text = query.text.strip()[:MAX_TEXT_LENGTH]
        if not text:
            raise ValidationError("Enter something to search for.")
        kind = await kind_for_item(
            self._repos, self._item_types, query.item_id, query.provider, scope
        )
        provider = await self._registry.require_enabled(self._settings, query.provider)
        return await provider.search(kind, text)
