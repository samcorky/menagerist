import uuid
from dataclasses import dataclass
from typing import ClassVar

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.domain.errors import ItemNotFoundError
from app.modules.enrichment.domain.rejected_match import RejectedMatch

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.access_guard import AccessGuard  # noqa: TC001
from app.shared_kernel.actor import Actor  # noqa: TC001
from app.shared_kernel.cqrs import QueryHandler


@dataclass(kw_only=True)
class ListRejectedMatchesQuery:
    """Request for the records ruled out for an item."""

    item_id: uuid.UUID


class ListRejectedMatches(
    QueryHandler[EnrichmentRepos, ListRejectedMatchesQuery, list[RejectedMatch]]
):
    """List the records ruled out for an item, newest first, so they can be undone."""

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_READ)

    def __init__(
        self, repos: EnrichmentRepos, guard: AccessGuard, item_types: ItemTypes
    ) -> None:
        super().__init__(repos, guard)
        self._item_types = item_types

    async def _handle(
        self, query: ListRejectedMatchesQuery, actor: Actor
    ) -> list[RejectedMatch]:
        """Return the item's rejections."""
        scope = self.scope(actor)
        if await self._item_types.of_item(query.item_id, scope=scope) is None:
            raise ItemNotFoundError(f"Item {query.item_id} not found")
        return await self._repos.rejections.list_for_item(query.item_id, scope=scope)
