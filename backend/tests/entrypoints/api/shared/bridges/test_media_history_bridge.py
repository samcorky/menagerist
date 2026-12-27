"""The media-to-graph bridge for history: files on an item show in its history."""

import uuid
from dataclasses import replace

from app.entrypoints.api.shared.bridges.media_history import GraphItemHistory
from app.modules.graph.adapters.persistence.in_memory_edge_repository import (
    InMemoryEdgeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_edge_type_repository import (
    InMemoryEdgeTypeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_repository import (
    InMemoryNodeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_type_repository import (
    InMemoryNodeTypeRepository,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.history import ChangeCause, HistoryKind, SubjectKind
from app.modules.graph.domain.node import Node
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.modules.media.domain.media_attachment import AttachmentTarget
from app.modules.media.domain.media_history import MediaAction, MediaChange, Origin
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.content_filter import ContentFilter

ALICE = uuid.UUID(int=101)


def _change(
    target_type: AttachmentTarget, target_id: uuid.UUID, action: MediaAction
) -> MediaChange:
    return MediaChange(
        action=action,
        asset_id=uuid.uuid7(),
        target_type=target_type,
        target_id=target_id,
        changes={"filename": {"new": "a.jpg"}},
    )


async def test_a_file_on_an_item_is_in_the_items_history() -> None:
    """A file on an item is in the items history."""
    repos = build_in_memory_graph_repos()
    assert repos.history is not None
    node = Node.create(owner_id=ALICE, name="Item", type=None)
    await repos.nodes.add(node)
    change = _change(AttachmentTarget.NODE, node.id, MediaAction.ADDED)

    await GraphItemHistory(repos).record(change, SYSTEM_ACTOR)

    (entry,) = await repos.history.list_for_item(node.id, scope=ContentFilter.of(ALICE))
    assert entry.subject_kind is SubjectKind.MEDIA
    assert entry.subject_id == change.asset_id
    assert entry.kind is HistoryKind.MEDIA_ADDED
    assert entry.owner_id == ALICE
    assert entry.item_ids == (node.id,)
    assert entry.target_id == node.id
    assert entry.changes == change.changes


async def test_the_group_an_applied_review_made_is_kept() -> None:
    """The file is undone together with the rest of the review."""
    repos = build_in_memory_graph_repos()
    assert repos.history is not None
    node = Node.create(owner_id=ALICE, name="Item", type=None)
    await repos.nodes.add(node)
    group = uuid.uuid7()
    change = replace(
        _change(AttachmentTarget.NODE, node.id, MediaAction.ADDED),
        origin=Origin(cause="enrichment", group_id=group),
    )

    await GraphItemHistory(repos).record(change, SYSTEM_ACTOR)

    (entry,) = await repos.history.list_for_item(node.id, scope=ContentFilter.of(ALICE))
    assert (entry.cause, entry.group_id) == (ChangeCause.ENRICHMENT, group)


async def test_a_file_on_a_connection_is_in_both_items_histories() -> None:
    """A file on a connection is in both items histories."""
    repos = build_in_memory_graph_repos()
    assert repos.history is not None
    source = Node.create(owner_id=ALICE, name="A", type=None)
    target = Node.create(owner_id=ALICE, name="B", type=None)
    await repos.nodes.add(source)
    await repos.nodes.add(target)
    edge = Edge.create(
        owner_id=ALICE, source_id=source.id, target_id=target.id, type="knows"
    )
    await repos.edges.add(edge)

    await GraphItemHistory(repos).record(
        _change(AttachmentTarget.EDGE, edge.id, MediaAction.REMOVED), SYSTEM_ACTOR
    )

    scope = ContentFilter.of(ALICE)
    for item in (source, target):
        (entry,) = await repos.history.list_for_item(item.id, scope=scope)
        assert entry.kind is HistoryKind.MEDIA_REMOVED


async def test_a_target_that_is_gone_is_skipped() -> None:
    """A target that is gone is skipped."""
    repos = build_in_memory_graph_repos()
    assert repos.history is not None
    bridge = GraphItemHistory(repos)

    await bridge.record(
        _change(AttachmentTarget.NODE, uuid.uuid7(), MediaAction.ADDED), SYSTEM_ACTOR
    )
    await bridge.record(
        _change(AttachmentTarget.EDGE, uuid.uuid7(), MediaAction.ADDED), SYSTEM_ACTOR
    )

    assert (
        await repos.history.list_for_item(uuid.uuid7(), scope=ContentFilter.everyone())
        == []
    )


async def test_nothing_is_written_where_no_history_is_kept() -> None:
    """Nothing is written where no history is kept."""
    repos = GraphRepos(
        nodes=InMemoryNodeRepository(),
        edges=InMemoryEdgeRepository(),
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
    )
    node = Node.create(owner_id=ALICE, name="Item", type=None)
    await repos.nodes.add(node)

    await GraphItemHistory(repos).record(
        _change(AttachmentTarget.NODE, node.id, MediaAction.ADDED), SYSTEM_ACTOR
    )

    assert repos.history is None


async def test_an_undo_is_recorded_with_what_it_puts_back() -> None:
    """The origin of a change carries the cause, run and entry onto the entry."""
    repos = build_in_memory_graph_repos()
    assert repos.history is not None
    node = Node.create(owner_id=ALICE, name="Item", type=None)
    await repos.nodes.add(node)
    run, undone = uuid.uuid7(), uuid.uuid7()
    change = replace(
        _change(AttachmentTarget.NODE, node.id, MediaAction.ADDED),
        origin=Origin(cause="undo", run_id=run, undoes=undone),
    )

    await GraphItemHistory(repos).record(change, SYSTEM_ACTOR)

    (entry,) = await repos.history.list_for_item(node.id, scope=ContentFilter.of(ALICE))
    assert (entry.cause, entry.run_id, entry.undoes) == (ChangeCause.UNDO, run, undone)


async def _edited_after(change: MediaChange) -> tuple[bool, bool]:
    """Whether recording `change` marked its item, and the far end, as worked on."""
    repos = build_in_memory_graph_repos()
    node = Node.create(owner_id=ALICE, name="Item", type=None)
    other = Node.create(owner_id=ALICE, name="Other", type=None)
    await repos.nodes.add(node)
    await repos.nodes.add(other)
    target = node.id
    if change.target_type is AttachmentTarget.EDGE:
        edge = Edge.create(
            owner_id=ALICE, source_id=node.id, target_id=other.id, type="by"
        )
        await repos.edges.add(edge)
        target = edge.id
    await GraphItemHistory(repos).record(
        replace(change, target_id=target), SYSTEM_ACTOR
    )
    scope = ContentFilter.everyone()
    read = await repos.nodes.get(node.id, scope=scope)
    far = await repos.nodes.get(other.id, scope=scope)
    assert read is not None
    assert far is not None
    return read.edited_at is not None, far.edited_at is not None


async def test_a_picture_the_person_adds_counts_as_working_on_the_item() -> None:
    """So the item comes up where they left off, as an edit to its fields does."""
    change = _change(AttachmentTarget.NODE, uuid.uuid7(), MediaAction.ADDED)

    assert await _edited_after(change) == (True, False)


async def test_a_cover_set_by_a_run_over_many_items_does_not() -> None:
    """A bulk or scheduled change is not the person working on the item."""
    change = replace(
        _change(AttachmentTarget.NODE, uuid.uuid7(), MediaAction.UPDATED),
        origin=Origin(cause="enrichment", run_id=uuid.uuid7()),
    )

    assert await _edited_after(change) == (False, False)


async def test_a_file_on_a_connection_marks_neither_end() -> None:
    """As a connection's own details do not."""
    change = _change(AttachmentTarget.EDGE, uuid.uuid7(), MediaAction.ADDED)

    assert await _edited_after(change) == (False, False)
