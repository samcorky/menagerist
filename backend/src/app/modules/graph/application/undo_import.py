"""Take back what one import did, leaving what the person has put to use since."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Final

import structlog

from app.modules.graph.application.delete_edge_type import (
    DeleteEdgeType,
    DeleteEdgeTypeCommand,
)
from app.modules.graph.application.delete_node import DeleteNode, DeleteNodeCommand
from app.modules.graph.application.delete_unused_node_type import (
    DeleteUnusedNodeType,
    DeleteUnusedNodeTypeCommand,
)
from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.undo_entry import EntryUndoer
from app.modules.graph.domain.errors import (
    EdgeTypeNotFoundError,
    HistoryEntryNotFoundError,
    NodeNotFoundError,
    NodeTypeNotFoundError,
)
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
    connection_values,
    edge_type_values,
    item_values,
    node_type_values,
)
from app.modules.graph.domain.import_undo import (
    ImportUndone,
    Kept,
    KeptReason,
    as_added,
    as_before,
)
from app.modules.graph.domain.undo import SkipReason, can_set_connection
from app.modules.graph.ports.collection_undo import CollectionUndo
from app.modules.graph.ports.item_use import ItemUse
from app.modules.graph.ports.unit_of_work import GraphUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import ConflictError, DomainError
from app.shared_kernel.progress import NULL_PROGRESS, Phase

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

    from app.modules.graph.domain.edge import Edge
    from app.modules.graph.domain.edge_type import EdgeType
    from app.modules.graph.domain.node import Node
    from app.modules.graph.domain.node_type import NodeType
    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.progress import ProgressReporter

logger = structlog.get_logger()

UNDO_IMPORT_PHASES: Final = (
    Phase(key="check", label="Checking what has changed", weight=1),
    Phase(key="undo", label="Undoing the import", weight=3),
)
_EDGE_PAGE: Final = 200
_GONE: Final = (NodeTypeNotFoundError, EdgeTypeNotFoundError)

type _Act = Callable[[HistoryEntry], Awaitable[None]]


@dataclass(frozen=True, kw_only=True)
class ImportUndoTools:
    """The use cases and ports that take each kind of thing back."""

    undoer: EntryUndoer
    use: ItemUse
    collections: CollectionUndo
    delete_item: DeleteNode
    delete_item_type: DeleteUnusedNodeType
    delete_connection_type: DeleteEdgeType


@dataclass(kw_only=True)
class UndoImportCommand:
    """Request to take back everything the import `run_id` did."""

    run_id: uuid.UUID


class UndoImport(CommandHandler[GraphUnitOfWork, UndoImportCommand, ImportUndone]):
    """Undo an import as new changes that name what they undo.

    What it added goes, items to Recently deleted; what it changed or deleted comes
    back. An item edited since, or with a connection, file or collection of the
    person's own, stays with the pictures and connections the import gave it. One that
    goes keeps its pictures too, so restoring it brings them back. Safe to run again
    after an interruption.

    The caller ends the progress, as it may have more to do.

    Raises:
        HistoryEntryNotFoundError: the import did nothing the history knows of.
    """

    access: ClassVar[Access] = Content(GraphPermission.ITEM_WRITE)

    def __init__(
        self,
        uow: GraphUnitOfWork,
        guard: AccessGuard,
        tools: ImportUndoTools,
        progress: ProgressReporter = NULL_PROGRESS,
    ) -> None:
        super().__init__(uow, guard)
        self._tools = tools
        self._progress = progress

    async def _handle(self, command: UndoImportCommand, actor: Actor) -> ImportUndone:
        """Take back collections, then connections, items, files and types."""
        scope = self.scope(actor)
        async with self._uow as repos:
            entries = (
                []
                if repos.history is None
                else await repos.history.list_for_run(command.run_id, scope=scope)
            )
        entries = [e for e in entries if e.cause is ChangeCause.IMPORT]
        if not entries:
            raise HistoryEntryNotFoundError("There is nothing of that import to undo.")
        await self._progress.begin(UNDO_IMPORT_PHASES)
        done = await _Undoing(
            self._uow, self._tools, self._progress, entries, actor, scope
        ).run()
        logger.info(
            "import undone",
            import_id=command.run_id,
            items=done.items_removed,
            kept=len(done.kept),
        )
        return done


class _Undoing:
    """One undo of an import: what it made, what is staying, and what came of it."""

    def __init__(
        self,
        uow: GraphUnitOfWork,
        tools: ImportUndoTools,
        progress: ProgressReporter,
        entries: Sequence[HistoryEntry],
        actor: Actor,
        scope: ContentFilter,
    ) -> None:
        self._uow = uow
        self._tools = tools
        self._progress = progress
        self._actor = actor
        self._scope = scope
        self._run_id = uuid.uuid7()
        # Newest first, so a thing goes before whatever it was made from.
        self._entries = list(reversed(entries))
        self._items = self._made(HistoryKind.ITEM_CREATED)
        self._connections = self._made(HistoryKind.CONNECTION_ADDED)
        self._files = {
            (e.target_id, e.subject_id)
            for e in entries
            if e.kind is HistoryKind.MEDIA_ADDED
        }
        # Items and connections of the import that stay, and its items that go or have.
        self._staying: set[uuid.UUID] = set()
        self._going: set[uuid.UUID] = set()
        self._done = ImportUndone()

    def _made(self, kind: HistoryKind) -> dict[uuid.UUID, HistoryEntry]:
        return {e.subject_id: e for e in self._entries if e.kind is kind}

    async def run(self) -> ImportUndone:
        """Look at everything first, so what stays keeps all the import gave it."""
        made = self._made(HistoryKind.COLLECTION_CREATED)
        await self._progress.start(
            "check", total=len(made) + len(self._items) + len(self._connections)
        )
        # Before the items: a collection that is kept keeps the items on it.
        await self._each(self._collection, HistoryKind.COLLECTION_CREATED)
        await self._look_at_connections()
        await self._look_at_items()
        rest = [e for e in self._entries if e.subject_kind != SubjectKind.COLLECTION]
        await self._progress.start("undo", total=len(rest))
        await self._each(self._connection, HistoryKind.CONNECTION_ADDED)
        await self._each(self._changed_item, HistoryKind.ITEM_UPDATED)
        await self._each(self._deleted_item, HistoryKind.ITEM_DELETED)
        await self._each(self._item, HistoryKind.ITEM_CREATED)
        await self._each(self._file, HistoryKind.MEDIA_ADDED, HistoryKind.MEDIA_UPDATED)
        await self._each(self._type, HistoryKind.TYPE_CREATED)
        return self._done

    async def _each(self, act: _Act, *kinds: HistoryKind) -> None:
        for entry in self._entries:
            if entry.kind in kinds:
                await act(entry)
                await self._progress.advance()

    def _keep(self, entry: HistoryEntry, label: str, reason: KeptReason) -> None:
        self._done.kept.append(
            Kept(
                kind=entry.subject_kind,
                subject_id=entry.subject_id,
                label=label,
                reason=reason,
            )
        )

    # ---- what stays ----

    async def _look_at_connections(self) -> None:
        """Keep a connection edited since, or given a file, and the items it joins."""
        attached = await self._tools.use.files(
            self._connections, scope=self._scope, on_connections=True
        )
        own_files = {target for target, asset in attached - self._files}
        for edge_id, entry in self._connections.items():
            async with self._uow as repos:
                edge = await repos.edges.get(edge_id, scope=self._scope)
                if edge is not None and (
                    reason := _edge_reason(entry, edge, own_files)
                ):
                    ends = {edge.source_id, edge.target_id}
                    # Only the import's own: an item the person had is not its to keep.
                    self._staying |= {edge_id} | (ends & self._items.keys())
                    self._keep(entry, await self._joined(repos, edge), reason)
            await self._progress.advance()

    async def _look_at_items(self) -> None:
        """Keep an item edited since, or that the person has put to use."""
        attached = await self._tools.use.files(self._items, scope=self._scope)
        used = {target for target, asset in attached - self._files}
        used |= await self._tools.use.collected(scope=self._scope)
        used |= self._staying
        for item_id, entry in self._items.items():
            async with self._uow as repos:
                item = await repos.nodes.get(item_id, scope=self._scope)
                reason: KeptReason | None = None
                if item is not None:
                    if await self._item_edited(repos, entry, item):
                        reason = KeptReason.EDITED
                    elif item_id in used or await self._connected(repos, item_id):
                        reason = KeptReason.IN_USE
                if item is None or reason is None:
                    self._going.add(item_id)
                else:
                    self._staying.add(item_id)
                    self._keep(entry, item.name, reason)
            await self._progress.advance()

    async def _item_edited(
        self, repos: GraphRepos, entry: HistoryEntry, item: Node
    ) -> bool:
        """Whether the person changed it; deleting its type took that off for them."""
        added = entry.changes
        if item.type is None and "type" in added:
            gone = await repos.node_types.get_by_slug(
                str(added["type"]["new"]), scope=self._scope
            )
            if gone is None:
                added = {k: c for k, c in added.items() if k != "type"}
        return not as_added(added, item_values(item))

    async def _connected(self, repos: GraphRepos, item_id: uuid.UUID) -> bool:
        """Whether the item has a connection the import did not make."""
        after: uuid.UUID | None = None
        while True:
            page = await repos.edges.list_for_node(
                item_id, scope=self._scope, after=after, limit=_EDGE_PAGE
            )
            if any(edge.id not in self._connections for edge in page):
                return True
            if len(page) < _EDGE_PAGE:
                return False
            after = page[-1].id

    async def _joined(self, repos: GraphRepos, edge: Edge) -> str:
        ends = [
            await repos.nodes.get(end, scope=self._scope)
            for end in (edge.source_id, edge.target_id)
        ]
        return " to ".join("Unknown" if end is None else end.name for end in ends)

    # ---- taking back ----

    async def _collection(self, entry: HistoryEntry) -> None:
        reason = await self._tools.collections.undo_creation(
            entry, self._actor, self._run_id
        )
        if reason is None:
            self._done.collections_removed += 1
        else:
            name = str(entry.changes.get("name", {}).get("new", ""))
            self._keep(entry, name, reason)

    async def _file(self, entry: HistoryEntry) -> None:
        """Take a file off an item the person had.

        One on something the import made goes or stays with it.
        """
        target, added = entry.target_id, entry.kind is HistoryKind.MEDIA_ADDED
        if target in self._done.gone:
            self._done.files_removed += added
            return
        if target is None or target in self._items or target in self._connections:
            return
        undone = await self._tools.undoer.undo(
            entry, self._actor, self._scope, run_id=self._run_id
        )
        if any(s.reason is SkipReason.NOT_ALLOWED for s in undone.skipped):
            name = str(entry.changes.get("filename", {}).get("new", "A file"))
            self._keep(entry, name, KeptReason.NOT_ALLOWED)
        else:
            self._done.files_removed += added

    async def _stays_joined(self, edge_id: uuid.UUID) -> bool:
        """Whether a connection is part of an item that stays, with both ends there."""
        async with self._uow as repos:
            edge = await repos.edges.get(edge_id, scope=self._scope)
            if edge is None:
                return False
            ends = {edge.source_id, edge.target_id}
            if not ends & self._staying or ends & self._going:
                return False
            others = [
                await repos.nodes.get(end, scope=self._scope)
                for end in ends - self._staying
            ]
        return all(other is not None for other in others)

    async def _connection(self, entry: HistoryEntry) -> None:
        edge_id = entry.subject_id
        if edge_id in self._staying or await self._stays_joined(edge_id):
            return
        await self._tools.undoer.undo(
            entry, self._actor, self._scope, run_id=self._run_id
        )
        async with self._uow as repos:
            edge = await repos.edges.get(edge_id, scope=self._scope)
            if edge is not None:
                self._keep(
                    entry, await self._joined(repos, edge), KeptReason.NOT_ALLOWED
                )
                return
        self._done.gone.add(edge_id)
        self._done.connections_removed += 1

    async def _changed_item(self, entry: HistoryEntry) -> None:
        """Put back each field the import wrote that has not changed since."""
        await self._tools.undoer.undo(
            entry, self._actor, self._scope, run_id=self._run_id
        )
        async with self._uow as repos:
            item = await repos.nodes.get(entry.subject_id, scope=self._scope)
        if item is None:
            return
        now = item_values(item)
        back = {k for k, c in entry.changes.items() if as_before(c, k, now)}
        if back:
            self._done.items_reverted += 1
            self._done.reverted[item.id] = {key: now.get(key) for key in back}
        left = {k: c for k, c in entry.changes.items() if k not in back}
        if left:
            refused = as_added(left, {k: v for k, v in now.items() if k in left})
            self._keep(
                entry,
                item.name,
                KeptReason.NOT_ALLOWED if refused else KeptReason.EDITED,
            )

    async def _deleted_item(self, entry: HistoryEntry) -> None:
        """Bring back an item the import deleted."""
        await self._tools.undoer.undo(
            entry, self._actor, self._scope, run_id=self._run_id
        )
        async with self._uow as repos:
            if await repos.nodes.get(entry.subject_id, scope=self._scope) is not None:
                self._done.items_restored += 1
                return
            gone = await repos.nodes.get_deleted(entry.subject_id, scope=self._scope)
        if gone is not None:
            self._keep(entry, gone.name, KeptReason.NOT_ALLOWED)

    async def _item(self, entry: HistoryEntry) -> None:
        """Move an item the import added to Recently deleted."""
        item_id = entry.subject_id
        if item_id in self._staying:
            return
        try:
            await self._tools.delete_item.handle(
                DeleteNodeCommand(
                    node_id=item_id,
                    cause=ChangeCause.UNDO,
                    run_id=self._run_id,
                    undoes=entry.id,
                ),
                self._actor,
            )
        except NodeNotFoundError:
            logger.info("item already gone", item_id=item_id)
        except DomainError:
            name = str(entry.changes.get("name", {}).get("new", ""))
            self._keep(entry, name, KeptReason.NOT_ALLOWED)
            return
        self._done.gone.add(item_id)
        self._done.items_removed += 1

    async def _type(self, entry: HistoryEntry) -> None:
        """Remove a type the import made, if it is as it was and nothing uses it."""
        label = str(entry.changes.get("label", {}).get("new", ""))
        if (reason := await self._type_reason(entry)) is not None:
            self._keep(entry, label, reason)
            return
        try:
            await self._delete_type(entry)
        except _GONE:
            logger.info("type already gone", type_id=entry.subject_id)
        except ConflictError:
            self._keep(entry, label, KeptReason.IN_USE)
            return
        except DomainError:
            self._keep(entry, label, KeptReason.NOT_ALLOWED)
            return
        self._done.types_removed += 1

    async def _type_reason(self, entry: HistoryEntry) -> KeptReason | None:
        """Why a type stays, before asking whether live things use it."""
        async with self._uow as repos:
            found: NodeType | EdgeType | None
            if entry.subject_kind is SubjectKind.NODE_TYPE:
                found = await repos.node_types.get(entry.subject_id, scope=self._scope)
                values = None if found is None else node_type_values(found)
            else:
                found = await repos.edge_types.get(entry.subject_id, scope=self._scope)
                values = None if found is None else edge_type_values(found)
            if found is None or values is None:
                return None
            if not as_added(entry.changes, values):
                return KeptReason.EDITED
            if entry.subject_kind is SubjectKind.NODE_TYPE:
                live, anything = await self._items_of(repos, str(found.slug))
            else:
                live, anything = await self._connections_of(repos, str(found.slug))
        if live:
            return KeptReason.IN_USE
        # Without its type, nothing in Recently deleted could be restored.
        return KeptReason.NEEDED if anything else None

    async def _items_of(self, repos: GraphRepos, slug: str) -> tuple[bool, bool]:
        """Whether a live item has the type, and whether any does, deleted or not."""
        live = await repos.nodes.list(scope=self._scope, after=None, limit=1, type=slug)
        return bool(live), await repos.nodes.has_any_of_type(slug, scope=self._scope)

    async def _connections_of(self, repos: GraphRepos, slug: str) -> tuple[bool, bool]:
        """The same, for a connection type."""
        return (
            await repos.edges.has_edges_of_type(slug, scope=self._scope),
            await repos.edges.has_any_of_type(slug, scope=self._scope),
        )

    async def _delete_type(self, entry: HistoryEntry) -> None:
        if entry.subject_kind is SubjectKind.NODE_TYPE:
            # A run of its own: restoring a type undoes the run that deleted it.
            await self._tools.delete_item_type.handle(
                DeleteUnusedNodeTypeCommand(
                    node_type_id=entry.subject_id,
                    cause=ChangeCause.UNDO,
                    run_id=uuid.uuid7(),
                    undoes=entry.id,
                ),
                self._actor,
            )
        else:
            await self._tools.delete_connection_type.handle(
                DeleteEdgeTypeCommand(
                    edge_type_id=entry.subject_id,
                    cause=ChangeCause.UNDO,
                    undoes=entry.id,
                ),
                self._actor,
            )


def _edge_reason(
    entry: HistoryEntry, edge: Edge, own_files: set[uuid.UUID]
) -> KeptReason | None:
    """Why a connection stays; its type is left out, as renaming a type rewrites it."""
    added = {k: c for k, c in entry.changes.items() if can_set_connection(k)}
    now = {k: v for k, v in connection_values(edge).items() if can_set_connection(k)}
    if not as_added(added, now):
        return KeptReason.EDITED
    return KeptReason.IN_USE if edge.id in own_files else None
