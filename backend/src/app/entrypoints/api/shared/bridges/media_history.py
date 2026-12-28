"""Record changes to an item's pictures and files in the item's history.

A change the person made themselves also counts as working on the item, as an edit
to its fields does, so it comes up where they left off.
"""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    counts_as_own_edit,
)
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
        """Add the entry for the item, or both ends of a connection.

        A file on an item that the person changed themselves marks the item as worked
        on; one on a connection marks neither end, as a connection's own details do not.
        """
        # all-users: the caller was checked on the file, and the entry belongs to the
        # owner of what it is attached to.
        scope = ContentFilter.everyone()
        at = datetime.now(UTC)
        owner: uuid.UUID | None
        item_ids: tuple[uuid.UUID, ...]
        if change.target_type is AttachmentTarget.NODE:
            node = await self._repos.nodes.get(change.target_id, scope=scope)
            if node is None:
                return
            owner, item_ids = node.owner_id, (node.id,)
            cause = ChangeCause(change.origin.cause)
            if counts_as_own_edit(cause, change.origin.run_id):
                await self._repos.nodes.mark_edited(node.id, at, scope=scope)
        else:
            edge = await self._repos.edges.get(change.target_id, scope=scope)
            if edge is None:
                return
            owner, item_ids = edge.owner_id, (edge.source_id, edge.target_id)
        if self._repos.history is None:
            return
        await self._repos.history.add(
            HistoryEntry.for_media(
                change.asset_id,
                owner,
                item_ids,
                _KINDS[change.action],
                actor,
                change.changes,
                at,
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
