"""Record changes to an item's pictures and files in the item's history."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos
from app.modules.graph.domain.history import ChangeCause, HistoryEntry, HistoryKind
from app.modules.media.domain.media_attachment import AttachmentTarget
from app.modules.media.domain.media_history import MediaAction
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.modules.media.domain.media_history import MediaChange
    from app.shared_kernel.actor import Actor

_KINDS = {
    MediaAction.ADDED: HistoryKind.MEDIA_ADDED,
    MediaAction.UPDATED: HistoryKind.MEDIA_UPDATED,
    MediaAction.REMOVED: HistoryKind.MEDIA_REMOVED,
}


class GraphItemHistory:
    """Writes media changes as history entries about the item they belong to."""

    def __init__(self, repos: GraphRepos) -> None:
        self._repos = repos

    async def record(self, change: MediaChange, actor: Actor) -> None:
        """Add the entry for the item, or both ends of a connection."""
        if self._repos.history is None:
            return
        # all-users: the caller was checked on the file, and the entry belongs to the
        # owner of what it is attached to.
        scope = ContentFilter.everyone()
        owner: uuid.UUID | None
        item_ids: tuple[uuid.UUID, ...]
        if change.target_type is AttachmentTarget.NODE:
            node = await self._repos.nodes.get(change.target_id, scope=scope)
            if node is None:
                return
            owner, item_ids = node.owner_id, (node.id,)
        else:
            edge = await self._repos.edges.get(change.target_id, scope=scope)
            if edge is None:
                return
            owner, item_ids = edge.owner_id, (edge.source_id, edge.target_id)
        await self._repos.history.add(
            HistoryEntry.for_media(
                change.asset_id,
                owner,
                item_ids,
                _KINDS[change.action],
                actor,
                change.changes,
                datetime.now(UTC),
                cause=ChangeCause(change.origin.cause),
                run_id=change.origin.run_id,
                undoes=change.origin.undoes,
                target_id=change.target_id,
                group_id=change.origin.group_id,
            )
        )


def build_item_history(session: AsyncSession) -> GraphItemHistory:
    """The recorder over `session`, the one a media change is made in."""
    return GraphItemHistory(build_graph_repos(session))
