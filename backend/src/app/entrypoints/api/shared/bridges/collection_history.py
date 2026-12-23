"""Keep a collection's changes in the shared history, which the graph module owns."""

from typing import TYPE_CHECKING

from app.modules.collections.domain.collection_history import (
    CollectionAction,
    CollectionCause,
    CollectionChange,
    CollectionHistoryEntry,
)
from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
)
from app.shared_kernel.paging import Page

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import PageRequest

_KINDS = {
    CollectionAction.CREATED: HistoryKind.COLLECTION_CREATED,
    CollectionAction.UPDATED: HistoryKind.COLLECTION_UPDATED,
    CollectionAction.DELETED: HistoryKind.COLLECTION_DELETED,
    CollectionAction.RESTORED: HistoryKind.COLLECTION_RESTORED,
    CollectionAction.ITEMS_ADDED: HistoryKind.COLLECTION_ITEMS_ADDED,
    CollectionAction.ITEMS_REMOVED: HistoryKind.COLLECTION_ITEMS_REMOVED,
}
_ACTIONS = {kind: action for action, kind in _KINDS.items()}


def _entry(entry: HistoryEntry) -> CollectionHistoryEntry:
    return CollectionHistoryEntry(
        id=entry.id,
        collection_id=entry.subject_id,
        action=_ACTIONS[entry.kind],
        actor_id=entry.actor_id,
        via_token=entry.via_token,
        cause=CollectionCause(entry.cause.value),
        run_id=entry.run_id,
        changes=entry.changes,
        at=entry.at,
        undoes=entry.undoes,
    )


class GraphCollectionHistory:
    """Writes and reads collection changes as history entries about the collection."""

    def __init__(self, repos: GraphRepos) -> None:
        self._repos = repos

    async def record(self, change: CollectionChange, actor: Actor) -> None:
        """Add the entry, owned by the collection's owner."""
        if self._repos.history is None:
            return
        await self._repos.history.add(
            HistoryEntry.for_subject(
                SubjectKind.COLLECTION,
                change.collection_id,
                change.owner_id,
                _KINDS[change.action],
                actor,
                change.changes,
                change.at,
                cause=ChangeCause(change.cause.value),
                run_id=change.run_id,
                undoes=change.undoes,
            )
        )

    async def page(
        self, collection_id: uuid.UUID, *, scope: ContentFilter, page: PageRequest
    ) -> Page[CollectionHistoryEntry]:
        """One page of the collection's entries in `scope`."""
        if self._repos.history is None:
            return Page(items=[], total=0)
        found = await self._repos.history.page_for_subject(
            SubjectKind.COLLECTION, collection_id, scope=scope, page=page
        )
        return Page(
            items=[_entry(e) for e in found.items],
            total=found.total,
            next=found.next,
        )

    async def get(
        self, collection_id: uuid.UUID, entry_id: uuid.UUID, *, scope: ContentFilter
    ) -> CollectionHistoryEntry | None:
        """The entry, when it is about the collection and in `scope`."""
        if self._repos.history is None:
            return None
        found = await self._repos.history.get(entry_id, scope=scope)
        if (
            found is None
            or found.subject_kind is not SubjectKind.COLLECTION
            or found.subject_id != collection_id
        ):
            return None
        return _entry(found)

    async def purge(self, collection_id: uuid.UUID) -> None:
        """Remove every entry of the collection."""
        if self._repos.history is not None:
            await self._repos.history.purge_for_subject(collection_id)


def build_collection_history(session: AsyncSession) -> GraphCollectionHistory:
    """The recorder over `session`, the one a collection change is made in."""
    return GraphCollectionHistory(build_graph_repos(session))
