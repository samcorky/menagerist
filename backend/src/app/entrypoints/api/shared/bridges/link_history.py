"""Record changes to an item's links to sources in the item's history."""

from typing import TYPE_CHECKING

from app.modules.enrichment.domain.link_history import LinkAction
from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos
from app.modules.graph.domain.history import ChangeCause, HistoryEntry, HistoryKind

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.enrichment.domain.link_history import LinkChange
    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.actor import Actor

_KINDS = {
    LinkAction.ADDED: HistoryKind.LINK_ADDED,
    LinkAction.UPDATED: HistoryKind.LINK_UPDATED,
    LinkAction.REMOVED: HistoryKind.LINK_REMOVED,
}


class GraphLinkHistory:
    """Writes link changes as history entries about the item they belong to."""

    def __init__(self, repos: GraphRepos) -> None:
        self._repos = repos

    async def record(self, change: LinkChange, actor: Actor) -> None:
        """Add the entry, which belongs to the owner of the link."""
        if self._repos.history is None:
            return
        await self._repos.history.add(
            HistoryEntry.for_link(
                change.link_id,
                change.owner_id,
                change.item_id,
                _KINDS[change.action],
                actor,
                change.changes,
                change.at,
                cause=ChangeCause(change.origin.cause),
                run_id=change.origin.run_id,
                undoes=change.origin.undoes,
                group_id=change.origin.group_id,
            )
        )


def build_link_history(session: AsyncSession) -> GraphLinkHistory:
    """The recorder over `session`, the one a link change is made in."""
    return GraphLinkHistory(build_graph_repos(session))
