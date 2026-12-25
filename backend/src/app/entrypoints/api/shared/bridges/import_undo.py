"""Undoing an import, composed over the modules it added things to."""

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.attach_target_access import (
    GraphAttachTargetAccess,
)
from app.entrypoints.api.shared.bridges.choice_list_source import PresetChoiceListSource
from app.entrypoints.api.shared.bridges.collection_history import (
    build_collection_history,
)
from app.entrypoints.api.shared.bridges.file_undo import MediaFileUndo
from app.entrypoints.api.shared.bridges.media_history import build_item_history
from app.entrypoints.api.shared.bridges.stored_queries import build_command_graph_repos
from app.modules.collections.adapters.persistence.unit_of_work import (
    build_collections_repos,
    create_collections_uow,
)
from app.modules.collections.application.undo_collection_creation import (
    CreationUndone,
    UndoCollectionCreation,
    UndoCollectionCreationCommand,
)
from app.modules.collections.domain.collection import CollectionKind
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_graph_repos,
    create_graph_uow,
)
from app.modules.graph.application.delete_edge import DeleteEdge
from app.modules.graph.application.delete_edge_type import DeleteEdgeType
from app.modules.graph.application.delete_node import DeleteNode
from app.modules.graph.application.delete_unused_node_type import DeleteUnusedNodeType
from app.modules.graph.application.restore_edge import RestoreEdge
from app.modules.graph.application.restore_edge_type import RestoreEdgeType
from app.modules.graph.application.restore_node import RestoreNode
from app.modules.graph.application.restore_node_type import RestoreNodeType
from app.modules.graph.application.undo_entry import EntryUndoer
from app.modules.graph.application.undo_import import (
    ImportUndoTools,
    UndoImport,
    UndoImportCommand,
)
from app.modules.graph.application.update_edge import UpdateEdge
from app.modules.graph.application.update_node import UpdateNode
from app.modules.graph.domain.history import SubjectKind
from app.modules.graph.domain.import_undo import KeptReason
from app.modules.media.adapters.persistence.unit_of_work import (
    build_media_repos,
    create_media_uow,
)
from app.modules.media.adapters.policy.content_type_attachment_policy import (
    ContentTypeAttachmentPolicy,
)
from app.modules.media.application.attach_media import AttachMedia
from app.modules.media.application.clear_media_cover import ClearMediaCover
from app.modules.media.application.detach_media import DetachMedia
from app.modules.media.application.set_media_cover import SetMediaCover
from app.modules.media.application.undo_media_change import UndoMediaChange
from app.modules.media.application.update_media import UpdateMedia
from app.modules.media.domain.media_attachment import AttachmentTarget
from app.modules.presets.adapters.persistence.unit_of_work import build_preset_repos
from app.modules.transfer.domain.item_import import (
    MAX_KEPT_LISTED,
    KeptBecause,
    KeptEntry,
    KeptKind,
    UndoOutcome,
)
from app.modules.transfer.ports.import_undoer import TakenBack
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import DomainError
from app.shared_kernel.paging import PageRequest
from app.shared_kernel.progress import NULL_PROGRESS

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncIterator, Callable, Collection
    from contextlib import AbstractAsyncContextManager

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.collections.ports.unit_of_work import CollectionsRepos
    from app.modules.graph.domain.history import HistoryEntry
    from app.modules.graph.domain.import_undo import ImportUndone
    from app.modules.media.ports.media_storage import MediaStoragePort
    from app.modules.media.ports.unit_of_work import MediaRepos
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.progress import ProgressReporter

_PAGE = 200


class ModulesItemUse:
    """Reads what the collections and media modules hold about items."""

    def __init__(
        self,
        collections: Callable[[], AbstractAsyncContextManager[CollectionsRepos]],
        media: Callable[[], AbstractAsyncContextManager[MediaRepos]],
    ) -> None:
        self._collections = collections
        self._media = media

    async def collected(self, *, scope: ContentFilter) -> set[uuid.UUID]:
        """The items on any live manual collection, one query for each collection."""
        found: set[uuid.UUID] = set()
        page = PageRequest(limit=_PAGE)
        async with self._collections() as repos:
            while True:
                held = await repos.collections.list(
                    scope=scope, page=page, kind=CollectionKind.MANUAL
                )
                for collection in held.items:
                    found |= await repos.memberships.item_ids(
                        collection.id, scope=scope
                    )
                if held.next is None:
                    return found
                page = PageRequest(limit=_PAGE, after=held.next)

    async def files(
        self,
        target_ids: Collection[uuid.UUID],
        *,
        scope: ContentFilter,
        on_connections: bool = False,
    ) -> set[tuple[uuid.UUID, uuid.UUID]]:
        """The files on the items or connections, in one query."""
        target = AttachmentTarget.EDGE if on_connections else AttachmentTarget.NODE
        async with self._media() as repos:
            found = await repos.attachments.list_files(target, target_ids, scope=scope)
        return {(attachment.target_id, asset.id) for attachment, asset in found}


class CollectionCreationUndo:
    """Takes back an imported collection through the collections use case."""

    def __init__(self, undo: UndoCollectionCreation) -> None:
        self._undo = undo

    async def undo_creation(
        self, entry: HistoryEntry, actor: Actor, run_id: uuid.UUID
    ) -> KeptReason | None:
        """Delete it, or say why it stays, in the graph's own terms."""
        # The caller read the entry by its run, so it has one.
        assert entry.run_id is not None
        try:
            outcome = await self._undo.handle(
                UndoCollectionCreationCommand(
                    collection_id=entry.subject_id,
                    made_by_run=entry.run_id,
                    run_id=run_id,
                    undoes=entry.id,
                ),
                actor,
            )
        except DomainError:
            return KeptReason.NOT_ALLOWED
        return KeptReason.EDITED if outcome is CreationUndone.CHANGED_SINCE else None


class FreshChoiceLists:
    """Reads each saved list in a session of its own, so a long undo holds none."""

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], scope: ContentFilter
    ) -> None:
        self._session_factory = session_factory
        self._scope = scope

    async def options(self, list_id: str) -> list[str] | None:
        """Return the options, or `None` if the list is missing or not a choice list."""
        async with self._session_factory() as session:
            return await PresetChoiceListSource(
                build_preset_repos(session), self._scope
            ).options(list_id)


@asynccontextmanager
async def open_undo_import(
    session_factory: async_sessionmaker[AsyncSession],
    actor: Actor,
    storage: MediaStoragePort,
    progress: ProgressReporter = NULL_PROGRESS,
) -> AsyncIterator[UndoImport]:
    """Undoing an import over Postgres, as `actor`."""
    guard = get_access_guard()
    uow = create_graph_uow(session_factory, build_command_graph_repos)
    lists = FreshChoiceLists(session_factory, guard.scope_for(actor))

    @asynccontextmanager
    async def collections() -> AsyncIterator[CollectionsRepos]:
        async with session_factory() as session:
            yield build_collections_repos(session)

    @asynccontextmanager
    async def media() -> AsyncIterator[MediaRepos]:
        async with session_factory() as session:
            yield build_media_repos(session)

    # Opened for putting a removed file back, which an import never needs: a session
    # takes no connection until it is used.
    async with session_factory() as targets:
        yield UndoImport(
            uow,
            guard,
            ImportUndoTools(
                undoer=EntryUndoer(
                    uow,
                    guard,
                    update_node=UpdateNode(uow, guard, lists),
                    update_edge=UpdateEdge(uow, guard, lists),
                    delete_edge=DeleteEdge(uow, guard),
                    restore_node=RestoreNode(uow, guard),
                    restore_edge=RestoreEdge(uow, guard),
                    restore_node_type=RestoreNodeType(uow, guard),
                    restore_edge_type=RestoreEdgeType(uow, guard),
                    files=_file_undo(session_factory, guard, storage, targets),
                ),
                use=ModulesItemUse(collections, media),
                collections=CollectionCreationUndo(
                    UndoCollectionCreation(
                        create_collections_uow(
                            session_factory, build_collection_history
                        ),
                        guard,
                    )
                ),
                delete_item=DeleteNode(uow, guard),
                delete_item_type=DeleteUnusedNodeType(uow, guard),
                delete_connection_type=DeleteEdgeType(uow, guard),
            ),
            progress,
        )


def _file_undo(
    session_factory: async_sessionmaker[AsyncSession],
    guard: AccessGuard,
    storage: MediaStoragePort,
    targets: AsyncSession,
) -> MediaFileUndo:
    uow = create_media_uow(session_factory, build_item_history)
    return MediaFileUndo(
        UndoMediaChange(
            uow,
            guard,
            attach=AttachMedia(
                uow,
                guard,
                storage,
                ContentTypeAttachmentPolicy(),
                GraphAttachTargetAccess(build_graph_repos(targets)),
            ),
            detach=DetachMedia(uow, guard, storage),
            update=UpdateMedia(uow, guard),
            set_cover=SetMediaCover(uow, guard),
            clear_cover=ClearMediaCover(uow, guard),
        )
    )


_KINDS = {
    SubjectKind.ITEM: KeptKind.ITEM,
    SubjectKind.CONNECTION: KeptKind.CONNECTION,
    SubjectKind.MEDIA: KeptKind.FILE,
    SubjectKind.NODE_TYPE: KeptKind.ITEM_TYPE,
    SubjectKind.EDGE_TYPE: KeptKind.RELATIONSHIP_TYPE,
    SubjectKind.COLLECTION: KeptKind.COLLECTION,
}


class ModulesImportUndoer:
    """Implements the transfer module's `ImportUndoer` over the graph's history."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        storage: MediaStoragePort,
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage

    async def did_anything(self, import_id: uuid.UUID) -> bool:
        """Whether the history has an entry of the import."""
        async with self._session_factory() as session:
            history = build_graph_repos(session).history
            # all-users: the worker asks about an import it has just run.
            scope = ContentFilter.everyone()
            return history is not None and await history.has_run(import_id, scope=scope)

    async def undo(
        self, import_id: uuid.UUID, actor: Actor, progress: ProgressReporter
    ) -> TakenBack:
        """Undo the import's run, and say so in the transfer module's terms."""
        async with open_undo_import(
            self._session_factory, actor, self._storage, progress
        ) as use_case:
            return _taken_back(
                await use_case.handle(UndoImportCommand(run_id=import_id), actor)
            )


def _taken_back(done: ImportUndone) -> TakenBack:
    return TakenBack(
        outcome=UndoOutcome(
            items_removed=done.items_removed,
            items_reverted=done.items_reverted,
            items_restored=done.items_restored,
            connections_removed=done.connections_removed,
            files_removed=done.files_removed,
            types_removed=done.types_removed,
            collections_removed=done.collections_removed,
            kept_count=len(done.kept),
            kept=tuple(
                KeptEntry(
                    kind=_KINDS[kept.kind],
                    id=kept.subject_id,
                    label=kept.label,
                    reason=KeptBecause(kept.reason.value),
                )
                for kept in done.kept[:MAX_KEPT_LISTED]
            ),
        ),
        gone=frozenset(done.gone),
        reverted=done.reverted,
    )
