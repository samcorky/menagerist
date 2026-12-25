"""Taking back what an import did, and leaving what was put to use since (#237)."""

import uuid
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.graph.adapters.persistence.in_memory_import_undo import (
    InMemoryCollectionUndo,
    InMemoryItemUse,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)
from app.modules.graph.application.create_edge import CreateEdge, CreateEdgeCommand
from app.modules.graph.application.create_edge_type import (
    CreateEdgeType,
    CreateEdgeTypeCommand,
)
from app.modules.graph.application.create_node import CreateNode, CreateNodeCommand
from app.modules.graph.application.create_node_type import (
    CreateNodeType,
    CreateNodeTypeCommand,
)
from app.modules.graph.application.delete_edge import DeleteEdge, DeleteEdgeCommand
from app.modules.graph.application.delete_edge_type import (
    DeleteEdgeType,
    DeleteEdgeTypeCommand,
)
from app.modules.graph.application.delete_node import DeleteNode, DeleteNodeCommand
from app.modules.graph.application.delete_node_type import (
    DeleteNodeType,
    DeleteNodeTypeCommand,
)
from app.modules.graph.application.delete_unused_node_type import (
    DeleteUnusedNodeType,
    DeleteUnusedNodeTypeCommand,
)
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
from app.modules.graph.application.undo_run import UndoRun, UndoRunCommand
from app.modules.graph.application.update_edge import UpdateEdge, UpdateEdgeCommand
from app.modules.graph.application.update_node import UpdateNode, UpdateNodeCommand
from app.modules.graph.application.update_node_type import (
    UpdateNodeType,
    UpdateNodeTypeCommand,
)
from app.modules.graph.domain.errors import HistoryEntryNotFoundError, NotUndoableError
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
)
from app.modules.graph.domain.import_undo import ImportUndone, KeptReason
from app.modules.graph.domain.undo import FileUndone, Skipped, SkipReason
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ForbiddenError
from app.shared_kernel.progress import RecordingProgress

if TYPE_CHECKING:
    from app.modules.graph.domain.edge import Edge
    from app.modules.graph.domain.edge_type import EdgeType
    from app.modules.graph.domain.node import Node
    from app.modules.graph.domain.node_type import NodeType

ME = Actor(id=uuid.UUID(int=7), roles=frozenset({"admin"}))
GUARD = InMemoryAccessGuard()
ALL = ContentFilter.everyone()
RUN = uuid.uuid7()
IMPORT: dict[str, Any] = {"cause": ChangeCause.IMPORT, "run_id": RUN}


class Files:
    """The file undo, taking each file off what it is on."""

    def __init__(self, use: InMemoryItemUse) -> None:
        self.use = use
        self.refuse = False

    async def undo(
        self, entry: HistoryEntry, actor: Actor, run_id: uuid.UUID | None
    ) -> FileUndone:
        """Reverse it if the file is still there."""
        assert entry.target_id is not None
        held = (entry.target_id, entry.subject_id)
        if held not in self.use.attached:
            left = Skipped(field="file", reason=SkipReason.CHANGED_SINCE)
            return FileUndone(skipped=(left,))
        if self.refuse:
            raise ForbiddenError("no")
        self.use.attached.discard(held)
        return FileUndone(reversed=True)


class World:
    """An in-memory graph, an import into it, and its undo."""

    def __init__(self) -> None:
        self.repos = build_in_memory_graph_repos()
        self.uow = create_in_memory_graph_uow(self.repos)
        self.use = InMemoryItemUse()
        self.collections = InMemoryCollectionUndo()
        self.files = Files(self.use)
        self.progress = RecordingProgress()
        self.update = UpdateNode(self.uow, GUARD)
        self.undoer = EntryUndoer(
            self.uow,
            GUARD,
            update_node=self.update,
            update_edge=UpdateEdge(self.uow, GUARD),
            delete_edge=DeleteEdge(self.uow, GUARD),
            restore_node=RestoreNode(self.uow, GUARD),
            restore_edge=RestoreEdge(self.uow, GUARD),
            restore_node_type=RestoreNodeType(self.uow, GUARD),
            restore_edge_type=RestoreEdgeType(self.uow, GUARD),
            files=self.files,
        )
        self.tools: dict[str, Any] = {
            "undoer": self.undoer,
            "use": self.use,
            "collections": self.collections,
            "delete_item": DeleteNode(self.uow, GUARD),
            "delete_item_type": DeleteUnusedNodeType(self.uow, GUARD),
            "delete_connection_type": DeleteEdgeType(self.uow, GUARD),
        }

    async def undo(self) -> ImportUndone:
        """Undo the import."""
        return await UndoImport(
            self.uow, GUARD, ImportUndoTools(**self.tools), self.progress
        ).handle(UndoImportCommand(run_id=RUN), ME)

    async def item(self, name: str, *, mine: bool = False, **more: Any) -> Node:  # noqa: ANN401
        """An item the import made, or one of the person's own."""
        return await CreateNode(self.uow, GUARD).handle(
            CreateNodeCommand(name=name, **more, **({} if mine else IMPORT)), ME
        )

    async def join(self, a: Node, b: Node, *, mine: bool = False) -> Edge:
        """A connection the import made, or one of the person's own."""
        return await CreateEdge(self.uow, GUARD).handle(
            CreateEdgeCommand(
                source_id=a.id, target_id=b.id, type="by", **({} if mine else IMPORT)
            ),
            ME,
        )

    async def edit(self, item: Node, **changes: Any) -> None:  # noqa: ANN401
        """Change an item, as the person unless told it is the import."""
        await self.update.handle(UpdateNodeCommand(node_id=item.id, **changes), ME)

    async def attach(self, target: uuid.UUID, *items: uuid.UUID) -> uuid.UUID:
        """A file the import put on an item, or on the connection joining `items`."""
        asset = uuid.uuid7()
        self.use.attached.add((target, asset))
        await self.record(
            SubjectKind.MEDIA,
            asset,
            HistoryKind.MEDIA_ADDED,
            items or (target,),
            target,
        )
        return asset

    async def record(
        self,
        subject: SubjectKind,
        subject_id: uuid.UUID,
        kind: HistoryKind,
        items: tuple[uuid.UUID, ...] = (),
        target: uuid.UUID | None = None,
    ) -> None:
        """An entry another module's import wrote."""
        assert self.repos.history is not None
        latest = await self.repos.history.list_for_run(RUN, scope=ALL)
        await self.repos.history.add(
            HistoryEntry(
                id=uuid.uuid7(),
                owner_id=ME.id,
                subject_kind=subject,
                subject_id=subject_id,
                item_ids=items,
                kind=kind,
                actor_id=ME.id,
                via_token=False,
                cause=ChangeCause.IMPORT,
                run_id=RUN,
                changes={"name": {"new": "Shelf"}},
                at=latest[-1].at if latest else (await self.item("x")).updated_at,
                target_id=target,
            )
        )

    async def live(self, item: Node) -> Node | None:
        """The item, or `None` while it is deleted."""
        return await self.repos.nodes.get(item.id, scope=ALL)

    async def live_edge(self, edge: Edge) -> Edge | None:
        """The connection, or `None` while it is deleted."""
        return await self.repos.edges.get(edge.id, scope=ALL)

    async def item_type(self, slug: str) -> NodeType:
        """An item type the import made."""
        return await CreateNodeType(self.uow, GUARD).handle(
            CreateNodeTypeCommand(slug=slug, label=slug.title(), **IMPORT), ME
        )

    async def connection_type(self, slug: str) -> EdgeType:
        """A connection type the import made."""
        return await CreateEdgeType(self.uow, GUARD).handle(
            CreateEdgeTypeCommand(slug=slug, label=slug.title(), **IMPORT), ME
        )


@pytest.fixture
def world() -> World:
    """A fresh world."""
    return World()


def reasons(done: ImportUndone) -> dict[str, KeptReason]:
    """What was kept, by name."""
    return {kept.label: kept.reason for kept in done.kept}


async def test_what_an_import_added_goes_and_can_come_back(world: World) -> None:
    """Items go to Recently deleted, as an undo that names the entry it puts back."""
    a, b = await world.item("A", type="film"), await world.item("B")
    edge = await world.join(a, b)
    await world.attach(a.id)
    await world.attach(edge.id, a.id, b.id)
    done = await world.undo()
    assert (done.items_removed, done.connections_removed, done.files_removed) == (
        2,
        1,
        2,
    )
    # Made along the way, and needed to restore them.
    assert reasons(done) == {"film": KeptReason.NEEDED, "By": KeptReason.NEEDED}
    # Left where they are, as an ordinary deletion does: clean-up removes a loose file.
    assert len(world.use.attached) == 2
    assert done.gone == {a.id, b.id, edge.id}
    assert await world.repos.nodes.get_deleted(a.id, scope=ALL) is not None
    assert world.repos.history is not None
    last = (await world.repos.history.list_for_item(a.id, scope=ALL))[0]
    assert last.kind is HistoryKind.ITEM_DELETED
    assert last.cause is ChangeCause.UNDO
    assert last.undoes is not None
    phases = [call[1] for call in world.progress.calls if call[0] == "start"]
    assert phases == ["check", "undo"]
    # The import ends it, once it has forgotten what went.
    assert ("done",) not in world.progress.calls


async def test_undoing_twice_gives_the_same_answer(world: World) -> None:
    """So one that was interrupted can simply be run again."""
    mine = await world.item("Mine", mine=True)
    a = await world.item("A", type="film")
    edge = await world.join(a, mine)
    await world.edit(mine, name="Theirs", tags=["x"], **IMPORT)
    await world.attach(mine.id)
    first = await world.undo()
    second = await world.undo()
    assert first.gone == second.gone == {a.id, edge.id}
    assert first.items_removed == second.items_removed == 1
    assert (
        first.reverted == second.reverted == {mine.id: {"name": "Mine", "tags": None}}
    )
    assert first.files_removed == second.files_removed == 1
    assert world.use.attached == set()
    assert reasons(second) == reasons(first)


async def test_an_edited_item_keeps_what_the_import_gave_it(world: World) -> None:
    """Its picture and the connection to an item that stays are part of it."""
    mine = await world.item("Mine", mine=True)
    edited, other = await world.item("Edited"), await world.item("Other")
    to_mine, to_other = await world.join(edited, mine), await world.join(edited, other)
    asset = await world.attach(edited.id)
    on_kept = await world.attach(to_mine.id, edited.id, mine.id)
    await world.edit(edited, description="Signed")
    done = await world.undo()
    assert reasons(done) == {"Edited": KeptReason.EDITED, "By": KeptReason.IN_USE}
    assert world.use.attached == {(edited.id, asset), (to_mine.id, on_kept)}
    assert await world.live(edited) is not None
    assert await world.live_edge(to_mine) is not None
    # The other end goes, so this one cannot stay.
    assert await world.live_edge(to_other) is None
    assert await world.live(other) is None


@pytest.mark.parametrize("how", ["connection", "file", "collection"])
async def test_an_item_put_to_use_is_kept(world: World, how: str) -> None:
    """A connection, file or collection of the person's own keeps it."""
    a, mine = await world.item("A"), await world.item("Mine", mine=True)
    if how == "connection":
        await world.join(mine, a, mine=True)
    elif how == "file":
        world.use.attached.add((a.id, uuid.uuid7()))
    else:
        world.use.on_collections.add(a.id)
    done = await world.undo()
    assert reasons(done) == {"A": KeptReason.IN_USE}
    assert await world.live(a) is not None


async def test_a_connection_changed_since_keeps_both_its_ends(world: World) -> None:
    """Whether its details were edited or a file was put on it."""
    a, b, c = [await world.item(name) for name in "ABC"]
    noted, filed = await world.join(a, b), await world.join(b, c)
    await UpdateEdge(world.uow, GUARD).handle(
        UpdateEdgeCommand(edge_id=noted.id, attributes={"note": "first"}), ME
    )
    world.use.attached.add((filed.id, uuid.uuid7()))
    done = await world.undo()
    assert reasons(done) == {
        "A to B": KeptReason.EDITED,
        "B to C": KeptReason.IN_USE,
        "A": KeptReason.IN_USE,
        "B": KeptReason.IN_USE,
        "C": KeptReason.IN_USE,
        "By": KeptReason.IN_USE,
    }
    assert await world.live_edge(noted) is not None


async def test_an_item_the_person_had_does_not_keep_what_it_was_given(
    world: World,
) -> None:
    """An edited connection to it keeps the imported end, and no more than that."""
    mine, other = await world.item("Mine", mine=True), await world.item("O", mine=True)
    a = await world.item("A")
    noted, extra = await world.join(a, mine), await world.join(mine, other)
    await world.attach(mine.id)
    await UpdateEdge(world.uow, GUARD).handle(
        UpdateEdgeCommand(edge_id=noted.id, attributes={"note": "first"}), ME
    )
    done = await world.undo()
    assert await world.live(a) is not None
    assert await world.live_edge(noted) is not None
    assert await world.live_edge(extra) is None
    assert (done.files_removed, world.use.attached) == (1, set())


@pytest.mark.parametrize("imported", [True, False])
async def test_a_connection_to_an_item_deleted_since_goes(
    world: World, imported: bool
) -> None:
    """Even from an item that stays: nobody could see it there."""
    a, b = await world.item("A"), await world.item("B", mine=not imported)
    edge = await world.join(a, b)
    await world.edit(a, description="Signed")
    await DeleteNode(world.uow, GUARD).handle(DeleteNodeCommand(node_id=b.id), ME)
    done = await world.undo()
    assert edge.id in done.gone
    assert await world.live(a) is not None


async def test_a_picture_that_cannot_be_taken_off_is_reported(world: World) -> None:
    """By its file name, or as a file when the entry has none."""
    mine = await world.item("Mine", mine=True)
    await world.attach(mine.id)
    world.files.refuse = True
    done = await world.undo()
    assert done.files_removed == 0
    assert reasons(done) == {"A file": KeptReason.NOT_ALLOWED}


async def test_items_whose_type_was_deleted_first_still_go(world: World) -> None:
    """Deleting the type took it off them, which is no edit of theirs."""
    kind = await world.item_type("fim")
    a, b = [await world.item(name, type="fim") for name in "AB"]
    await DeleteNodeType(world.uow, GUARD).handle(
        DeleteNodeTypeCommand(node_type_id=kind.id), ME
    )
    await world.edit(b, name="Mine now")
    done = await world.undo()
    assert await world.live(a) is None
    assert reasons(done) == {"Mine now": KeptReason.EDITED}
    assert done.types_removed == 1


async def test_an_item_the_person_took_the_type_off_is_kept(world: World) -> None:
    """The type is still there, so it was their doing."""
    a = await world.item("A", type="film")
    await world.edit(a, clear_type=True)
    assert reasons(await world.undo())["A"] is KeptReason.EDITED


async def test_a_long_list_of_connections_is_read_to_the_end(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One of the person's own among the last of them still counts."""
    monkeypatch.setattr("app.modules.graph.application.undo_import._EDGE_PAGE", 1)
    a, b, mine = (
        await world.item("A"),
        await world.item("B"),
        await world.item("Mine", mine=True),
    )
    await world.join(a, b)
    await world.join(a, mine, mine=True)
    done = await world.undo()
    assert reasons(done)["A"] is KeptReason.IN_USE
    assert await world.live(b) is None


async def test_changed_items_get_their_old_values_back(world: World) -> None:
    """Only where the import's value still stands."""
    mine = await world.item("Mine", mine=True, tags=["old"])
    await world.edit(mine, name="New", tags=["new"], **IMPORT)
    await world.edit(mine, tags=["mine"])
    done = await world.undo()
    assert done.items_reverted == 1
    assert done.reverted == {mine.id: {"name": "Mine"}}
    assert reasons(done) == {"Mine": KeptReason.EDITED}
    now = await world.live(mine)
    assert now is not None
    assert (now.name, now.tags) == ("Mine", ["mine"])


async def test_a_change_that_cannot_be_put_back_is_reported(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The item still holds the import's value, as the update was refused."""
    mine = await world.item("Mine", mine=True)
    await world.edit(mine, name="New", **IMPORT)

    async def refuse(*_: object, **__: object) -> None:
        raise ForbiddenError("no")

    monkeypatch.setattr(world.update, "handle", refuse)
    done = await world.undo()
    assert done.items_reverted == 0
    assert reasons(done) == {"New": KeptReason.NOT_ALLOWED}


async def test_a_changed_item_deleted_since_is_left(world: World) -> None:
    """There is nothing to put back on it."""
    mine = await world.item("Mine", mine=True)
    await world.edit(mine, name="New", **IMPORT)
    await DeleteNode(world.uow, GUARD).handle(DeleteNodeCommand(node_id=mine.id), ME)
    done = await world.undo()
    assert (done.items_reverted, done.kept, done.reverted) == (0, [], {})


async def test_items_the_import_deleted_come_back(world: World) -> None:
    """One deleted for good since is not there to report."""
    a, b = await world.item("A", mine=True), await world.item("B", mine=True)
    for item in (a, b):
        await world.tools["delete_item"].handle(
            DeleteNodeCommand(node_id=item.id, **IMPORT), ME
        )
    await world.repos.nodes.purge(b.id)
    done = await world.undo()
    assert (done.items_restored, done.kept) == (1, [])
    assert await world.live(a) is not None


async def test_a_deleted_item_that_cannot_come_back_is_reported(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """By its name."""
    a = await world.item("A", mine=True)
    await world.tools["delete_item"].handle(
        DeleteNodeCommand(node_id=a.id, **IMPORT), ME
    )

    async def refuse(*_: object) -> None:
        raise ForbiddenError("no")

    monkeypatch.setattr(world.undoer._restore_node, "handle", refuse)
    assert reasons(await world.undo()) == {"A": KeptReason.NOT_ALLOWED}


async def test_things_the_person_already_removed_count_as_gone(world: World) -> None:
    """Their source links are to be forgotten too."""
    a, b = await world.item("A"), await world.item("B")
    edge = await world.join(a, b)
    file_on_edge = await world.attach(edge.id, a.id, b.id)
    world.use.attached.discard((edge.id, file_on_edge))
    await DeleteEdge(world.uow, GUARD).handle(DeleteEdgeCommand(edge_id=edge.id), ME)
    await DeleteNode(world.uow, GUARD).handle(DeleteNodeCommand(node_id=a.id), ME)
    done = await world.undo()
    assert done.gone == {a.id, b.id, edge.id}
    # The file went with the connection it was on.
    assert done.files_removed == 1
    assert reasons(done) == {"By": KeptReason.NEEDED}


async def test_an_item_deleted_while_undoing_is_not_a_failure(world: World) -> None:
    """It went between the look and the delete."""
    a = await world.item("A")
    delete = world.tools["delete_item"]

    class Late(DeleteNode):
        async def _handle(self, command: DeleteNodeCommand, actor: Actor) -> None:
            await delete.handle(DeleteNodeCommand(node_id=command.node_id), actor)
            await super()._handle(command, actor)

    world.tools["delete_item"] = Late(world.uow, GUARD)
    done = await world.undo()
    assert done.gone == {a.id}


async def test_a_connection_that_cannot_go_is_reported(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the names of the items it joins; an end that has gone is unknown."""
    a, b = await world.item("A", mine=True), await world.item("B", mine=True)
    edge = await world.join(a, b)
    await DeleteNode(world.uow, GUARD).handle(DeleteNodeCommand(node_id=b.id), ME)

    async def refuse(*_: object) -> None:
        raise ForbiddenError("no")

    monkeypatch.setattr(world.undoer._delete_edge, "handle", refuse)
    done = await world.undo()
    assert reasons(done)["A to Unknown"] is KeptReason.NOT_ALLOWED
    assert edge.id not in done.gone


async def test_types_go_unless_edited_or_in_use(world: World) -> None:
    """A type of the import's that the person has taken up stays."""
    spare, used, edited = [
        await world.item_type(slug) for slug in ("spare", "used", "edited")
    ]
    link = await world.connection_type("made-by")
    await world.item("Mine", mine=True, type="used")
    await UpdateNodeType(world.uow, GUARD).handle(
        UpdateNodeTypeCommand(node_type_id=edited.id, description="Mine now"), ME
    )
    done = await world.undo()
    assert reasons(done) == {"Used": KeptReason.IN_USE, "Edited": KeptReason.EDITED}
    assert done.types_removed == 2
    assert await world.repos.node_types.get(spare.id, scope=ALL) is None
    assert await world.repos.node_types.get(used.id, scope=ALL) is not None
    assert await world.repos.edge_types.get(link.id, scope=ALL) is None
    assert world.repos.history is not None
    # A run of its own, so bringing a type back does not bring the import back.
    deleted = [
        e
        for e in world.repos.history._entries  # type: ignore[attr-defined]
        if e.kind is HistoryKind.TYPE_DELETED
    ]
    assert len({e.run_id for e in deleted}) == 2
    assert all(e.cause is ChangeCause.UNDO and e.undoes for e in deleted)


async def test_types_already_gone_or_refused(world: World) -> None:
    """One that has gone counts as removed; a refusal is reported."""
    gone = await world.item_type("gone")
    link = await world.connection_type("gone-too")
    await world.item_type("refused")
    await DeleteUnusedNodeType(world.uow, GUARD).handle(
        DeleteUnusedNodeTypeCommand(node_type_id=gone.id), ME
    )
    await DeleteEdgeType(world.uow, GUARD).handle(
        DeleteEdgeTypeCommand(edge_type_id=link.id), ME
    )

    class Refusing(DeleteUnusedNodeType):
        async def _handle(
            self, command: DeleteUnusedNodeTypeCommand, actor: Actor
        ) -> None:
            if command.node_type_id != gone.id:
                raise ForbiddenError("no")
            await super()._handle(command, actor)

    world.tools["delete_item_type"] = Refusing(world.uow, GUARD)
    done = await world.undo()
    assert done.types_removed == 2
    assert reasons(done) == {"Refused": KeptReason.NOT_ALLOWED}


async def test_collections_go_first_or_are_reported(world: World) -> None:
    """The collections module says which stay."""
    await world.item("A")
    kept, removed = uuid.uuid7(), uuid.uuid7()
    for collection in (kept, removed):
        await world.record(
            SubjectKind.COLLECTION, collection, HistoryKind.COLLECTION_CREATED
        )
    world.collections.keep[kept] = KeptReason.EDITED
    done = await world.undo()
    assert world.collections.removed == [removed]
    assert done.collections_removed == 1
    assert reasons(done) == {"Shelf": KeptReason.EDITED}


async def test_an_import_the_history_does_not_know_is_refused(world: World) -> None:
    """Such as one from before imports were recorded, or a bulk action's id."""
    with pytest.raises(HistoryEntryNotFoundError):
        await world.undo()
    a = await world.item("A", mine=True)
    await world.edit(a, name="B", cause=ChangeCause.BULK, run_id=RUN)
    with pytest.raises(HistoryEntryNotFoundError):
        await world.undo()
    world.repos.history = None
    with pytest.raises(HistoryEntryNotFoundError):
        await world.undo()


async def test_an_import_is_not_undone_as_a_bulk_action(world: World) -> None:
    """It may be far too long for one request, and has its own rules."""
    await world.item("A")
    with pytest.raises(NotUndoableError):
        await UndoRun(world.uow, GUARD, world.undoer).handle(
            UndoRunCommand(run_id=RUN), ME
        )


async def test_a_type_with_a_subtype_of_the_persons_stays(world: World) -> None:
    """The subtype builds on it, though no item has it."""
    await world.item_type("media")
    await CreateNodeType(world.uow, GUARD).handle(
        CreateNodeTypeCommand(slug="vinyl", label="Vinyl", parent="media"), ME
    )
    assert reasons(await world.undo()) == {"Media": KeptReason.IN_USE}


async def test_an_item_that_cannot_be_deleted_does_not_stop_the_rest(
    world: World,
) -> None:
    """It is reported, and the others still go."""
    a, b = await world.item("A"), await world.item("B")

    class Refusing(DeleteNode):
        async def _handle(self, command: DeleteNodeCommand, actor: Actor) -> None:
            if command.node_id == a.id:
                raise ForbiddenError("no")
            await super()._handle(command, actor)

    world.tools["delete_item"] = Refusing(world.uow, GUARD)
    done = await world.undo()
    assert reasons(done) == {"A": KeptReason.NOT_ALLOWED}
    assert done.gone == {b.id}
