"""Count what changed in a person's items that they did not do themselves."""

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.modules.graph.domain.history import ChangeCount
    from app.shared_kernel.actor import Actor


@dataclass(frozen=True, kw_only=True)
class SummariseChangesQuery:
    """The time to count from: changes after it are reported."""

    since: datetime


class SummariseChanges(
    QueryHandler[GraphRepos, SummariseChangesQuery, list["ChangeCount"]]
):
    """Items added, changed or deleted since a time, by cause, among the person's own.

    Their own edits are left out: they know about those. An import, an enrichment run,
    a bulk change, the system and anything made with an access token are counted.
    """

    access: ClassVar[Access] = Content(GraphPermission.ITEM_READ)

    async def _handle(
        self, query: SummariseChangesQuery, actor: Actor
    ) -> list[ChangeCount]:
        if self._repos.history is None:
            return []
        return await self._repos.history.count_news_since(
            scope=self.scope(actor), since=query.since
        )
