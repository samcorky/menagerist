"""Changes to item types and connection types are kept as history (#1330)."""

import uuid
from typing import Any

import pytest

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
    create_in_memory_graph_uow,
)
from app.modules.graph.application.create_edge import CreateEdge, CreateEdgeCommand
from app.modules.graph.application.create_edge_type import (
    CreateEdgeType,
    CreateEdgeTypeCommand,
)
from app.modules.graph.application.create_edges import CreateEdges, CreateEdgesCommand
from app.modules.graph.application.create_node import CreateNode, CreateNodeCommand
from app.modules.graph.application.create_node_type import (
    CreateNodeType,
    CreateNodeTypeCommand,
)
from app.modules.graph.application.delete_edge_type import (
    DeleteEdgeType,
    DeleteEdgeTypeCommand,
)
from app.modules.graph.application.delete_node_type import (
    DeleteNodeType,
    DeleteNodeTypeCommand,
)
from app.modules.graph.application.delete_unused_node_type import (
    DeleteUnusedNodeType,
    DeleteUnusedNodeTypeCommand,
)
from app.modules.graph.application.list_type_history import (
    ListTypeHistory,
    ListTypeHistoryQuery,
)
from app.modules.graph.application.purge_edge_type_attribute import (
    PurgeEdgeTypeAttribute,
    PurgeEdgeTypeAttributeCommand,
)
from app.modules.graph.application.purge_node_type_attribute import (
    PurgeNodeTypeAttribute,
    PurgeNodeTypeAttributeCommand,
)
from app.modules.graph.application.record_history import forget_type
from app.modules.graph.application.update_edge_type import (
    UpdateEdgeType,
    UpdateEdgeTypeCommand,
)
from app.modules.graph.application.update_node import UpdateNode, UpdateNodeCommand
from app.modules.graph.application.update_node_type import (
    UpdateNodeType,
    UpdateNodeTypeCommand,
)
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.errors import EdgeTypeNotFoundError, NodeTypeNotFoundError
from app.modules.graph.domain.history import (
    ChangeCause,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
)
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.modules.graph.domain.type_settings import TypeSettings
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest, SortOrder

OWNER = SYSTEM_ACTOR.id
GUARD = InMemoryAccessGuard()


def _schema(**fields: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": fields}


async def _entries(
    repos: GraphRepos, kind: SubjectKind, type_id: uuid.UUID
) -> list[HistoryEntry]:
    assert repos.history is not None
    page = await repos.history.page_for_subject(
        kind,
        type_id,
        scope=ContentFilter.everyone(),
        page=PageRequest(limit=50, after=None, sort="created_at", order=SortOrder.DESC),
    )
    return list(reversed(page.items))


async def test_creating_an_item_type_records_everything_it_holds() -> None:
    """Creating an item type records everything it holds."""
    repos = build_in_memory_graph_repos()
    made = await CreateNodeType(create_in_memory_graph_uow(repos), GUARD).handle(
        CreateNodeTypeCommand(
            slug="film",
            label="Film",
            colour="red",
            attributes_schema=_schema(year={"type": "integer", "title": "Year"}),
            settings=TypeSettings(card_fit="fit"),
        ),
        SYSTEM_ACTOR,
    )

    ((entry),) = await _entries(repos, SubjectKind.NODE_TYPE, made.id)

    assert entry.kind is HistoryKind.TYPE_CREATED
    assert entry.item_ids == ()
    assert entry.owner_id == OWNER
    assert entry.changes["label"] == {"new": "Film"}
    assert entry.changes["colour"] == {"new": "red"}
    assert entry.changes["fields.year"] == {"new": {"type": "integer", "title": "Year"}}
    assert entry.changes["settings.card_fit"] == {"new": "fit"}


async def test_changing_a_field_records_its_old_and_new_definition() -> None:
    """Changing a field records its old and new definition."""
    repos = build_in_memory_graph_repos()
    uow = create_in_memory_graph_uow(repos)
    made = await CreateNodeType(uow, GUARD).handle(
        CreateNodeTypeCommand(
            slug="film",
            label="Film",
            attributes_schema=_schema(
                year={"type": "integer", "title": "Year"},
                old={"type": "string", "title": "Old"},
            ),
        ),
        SYSTEM_ACTOR,
    )

    await UpdateNodeType(uow, GUARD).handle(
        UpdateNodeTypeCommand(
            node_type_id=made.id,
            label="Movie",
            attributes_schema=_schema(
                year={"type": "integer", "title": "Released"},
                new={"type": "string", "title": "New"},
            ),
        ),
        SYSTEM_ACTOR,
    )

    _, entry = await _entries(repos, SubjectKind.NODE_TYPE, made.id)
    assert entry.kind is HistoryKind.TYPE_UPDATED
    assert entry.changes["label"] == {"old": "Film", "new": "Movie"}
    assert entry.changes["fields.year"] == {
        "old": {"type": "integer", "title": "Year"},
        "new": {"type": "integer", "title": "Released"},
    }
    assert entry.changes["fields.new"] == {"new": {"type": "string", "title": "New"}}
    assert entry.changes["fields.old"] == {"old": {"type": "string", "title": "Old"}}


async def test_an_update_that_changes_nothing_records_nothing() -> None:
    """An update that changes nothing records nothing."""
    repos = build_in_memory_graph_repos()
    uow = create_in_memory_graph_uow(repos)
    made = await CreateNodeType(uow, GUARD).handle(
        CreateNodeTypeCommand(slug="film", label="Film"), SYSTEM_ACTOR
    )

    await UpdateNodeType(uow, GUARD).handle(
        UpdateNodeTypeCommand(node_type_id=made.id, label="Film"), SYSTEM_ACTOR
    )

    assert len(await _entries(repos, SubjectKind.NODE_TYPE, made.id)) == 1


async def test_deleting_an_item_type_keeps_what_it_was() -> None:
    """Deleting an item type keeps what it was."""
    repos = build_in_memory_graph_repos()
    uow = create_in_memory_graph_uow(repos)
    made = await CreateNodeType(uow, GUARD).handle(
        CreateNodeTypeCommand(slug="film", label="Film"), SYSTEM_ACTOR
    )

    await DeleteNodeType(uow, GUARD).handle(
        DeleteNodeTypeCommand(node_type_id=made.id), SYSTEM_ACTOR
    )

    _, entry = await _entries(repos, SubjectKind.NODE_TYPE, made.id)
    assert entry.kind is HistoryKind.TYPE_DELETED
    assert entry.changes["label"] == {"old": "Film"}


async def test_deleting_an_unused_item_type_is_recorded_too() -> None:
    """Deleting an unused item type is recorded too."""
    repos = build_in_memory_graph_repos()
    uow = create_in_memory_graph_uow(repos)
    made = await CreateNodeType(uow, GUARD).handle(
        CreateNodeTypeCommand(slug="film", label="Film"), SYSTEM_ACTOR
    )

    await DeleteUnusedNodeType(uow, GUARD).handle(
        DeleteUnusedNodeTypeCommand(node_type_id=made.id), SYSTEM_ACTOR
    )

    _, entry = await _entries(repos, SubjectKind.NODE_TYPE, made.id)
    assert entry.kind is HistoryKind.TYPE_DELETED


async def test_a_connection_type_is_recorded_from_creation_to_deletion() -> None:
    """A connection type is recorded from creation to deletion."""
    repos = build_in_memory_graph_repos()
    uow = create_in_memory_graph_uow(repos)
    made = await CreateEdgeType(uow, GUARD).handle(
        CreateEdgeTypeCommand(
            slug="owns", label="Owns", reverse_label="Owned by", holder="source"
        ),
        SYSTEM_ACTOR,
    )
    await UpdateEdgeType(uow, GUARD).handle(
        UpdateEdgeTypeCommand(edge_type_id=made.id, slug="holds", label="Holds"),
        SYSTEM_ACTOR,
    )
    await DeleteEdgeType(uow, GUARD).handle(
        DeleteEdgeTypeCommand(edge_type_id=made.id), SYSTEM_ACTOR
    )

    created, updated, deleted = await _entries(repos, SubjectKind.EDGE_TYPE, made.id)

    assert created.kind is HistoryKind.TYPE_CREATED
    assert created.changes["holder"] == {"new": "source"}
    assert created.changes["reverse_label"] == {"new": "Owned by"}
    assert updated.kind is HistoryKind.TYPE_UPDATED
    assert updated.changes["slug"] == {"old": "owns", "new": "holds"}
    assert updated.changes["label"] == {"old": "Owns", "new": "Holds"}
    assert deleted.kind is HistoryKind.TYPE_DELETED


async def test_purging_a_field_records_the_type_beside_its_items() -> None:
    """Purging a field records the type beside its items."""
    repos = build_in_memory_graph_repos()
    node_type = NodeType.create(owner_id=OWNER, slug="film", label="Film")
    await repos.node_types.add(node_type)
    item = Node.create(
        owner_id=OWNER, name="A", type="film", attributes={"old": 1, "sub": {"x": 1}}
    )
    await repos.nodes.add(item)
    uow = create_in_memory_graph_uow(repos)

    await PurgeNodeTypeAttribute(uow, GUARD).handle(
        PurgeNodeTypeAttributeCommand(node_type_id=node_type.id, key="old"),
        SYSTEM_ACTOR,
    )

    (entry,) = await _entries(repos, SubjectKind.NODE_TYPE, node_type.id)
    assert entry.kind is HistoryKind.TYPE_PURGED
    assert entry.changes == {"purged": {"new": "old"}}
    assert entry.run_id is not None
    assert repos.history is not None
    (item_entry,) = await repos.history.list_for_item(
        item.id, scope=ContentFilter.everyone()
    )
    assert item_entry.run_id == entry.run_id
    assert item_entry.cause is ChangeCause.SYSTEM


async def test_purging_a_sub_field_names_the_group_and_the_field() -> None:
    """Purging a sub field names the group and the field."""
    repos = build_in_memory_graph_repos()
    edge_type = EdgeType.create(owner_id=OWNER, slug="owns", label="Owns")
    await repos.edge_types.add(edge_type)

    await PurgeEdgeTypeAttribute(create_in_memory_graph_uow(repos), GUARD).handle(
        PurgeEdgeTypeAttributeCommand(
            edge_type_id=edge_type.id, key="rows", sub_key="cell"
        ),
        SYSTEM_ACTOR,
    )

    (entry,) = await _entries(repos, SubjectKind.EDGE_TYPE, edge_type.id)
    assert entry.changes == {"purged": {"new": "rows.cell"}}


async def test_the_history_is_read_for_whoever_can_read_the_type() -> None:
    """The history is read for whoever can read the type."""
    repos = build_in_memory_graph_repos()
    made = await CreateNodeType(create_in_memory_graph_uow(repos), GUARD).handle(
        CreateNodeTypeCommand(slug="film", label="Film"), SYSTEM_ACTOR
    )
    reader = ListTypeHistory(repos, GUARD)

    page = await reader.handle(
        ListTypeHistoryQuery(
            subject_kind=SubjectKind.NODE_TYPE, type_id=made.id, limit=10
        ),
        SYSTEM_ACTOR,
    )

    assert [e.kind for e in page.items] == [HistoryKind.TYPE_CREATED]


@pytest.mark.parametrize(
    ("kind", "error"),
    [
        (SubjectKind.NODE_TYPE, NodeTypeNotFoundError),
        (SubjectKind.EDGE_TYPE, EdgeTypeNotFoundError),
    ],
)
async def test_the_history_of_a_missing_type_is_not_found(
    kind: SubjectKind, error: type[Exception]
) -> None:
    """The history of a missing type is not found."""
    reader = ListTypeHistory(build_in_memory_graph_repos(), GUARD)

    with pytest.raises(error):
        await reader.handle(
            ListTypeHistoryQuery(subject_kind=kind, type_id=uuid.uuid4(), limit=10),
            SYSTEM_ACTOR,
        )


async def test_the_history_is_empty_where_none_is_kept() -> None:
    """The history is empty where none is kept."""
    repos = GraphRepos(
        nodes=InMemoryNodeRepository(),
        edges=InMemoryEdgeRepository(),
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
    )
    node_type = NodeType.create(owner_id=OWNER, slug="film", label="Film")
    await repos.node_types.add(node_type)

    page = await ListTypeHistory(repos, GUARD).handle(
        ListTypeHistoryQuery(
            subject_kind=SubjectKind.NODE_TYPE, type_id=node_type.id, limit=10
        ),
        SYSTEM_ACTOR,
    )

    assert page.items == []


async def test_forgetting_a_type_removes_only_its_entries() -> None:
    """Forgetting a type removes only its entries."""
    repos = build_in_memory_graph_repos()
    uow = create_in_memory_graph_uow(repos)
    keep = await CreateNodeType(uow, GUARD).handle(
        CreateNodeTypeCommand(slug="book", label="Book"), SYSTEM_ACTOR
    )
    gone = await CreateNodeType(uow, GUARD).handle(
        CreateNodeTypeCommand(slug="film", label="Film"), SYSTEM_ACTOR
    )

    await forget_type(repos, gone.id)

    assert await _entries(repos, SubjectKind.NODE_TYPE, gone.id) == []
    assert len(await _entries(repos, SubjectKind.NODE_TYPE, keep.id)) == 1


async def test_forgetting_does_nothing_where_no_history_is_kept() -> None:
    """Forgetting does nothing where no history is kept."""
    repos = GraphRepos(
        nodes=InMemoryNodeRepository(),
        edges=InMemoryEdgeRepository(),
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
    )

    await forget_type(repos, uuid.uuid4())

    assert repos.history is None


async def _type_entry(repos: GraphRepos, kind: SubjectKind, slug: str) -> HistoryEntry:
    assert repos.history is not None
    types = repos.node_types if kind is SubjectKind.NODE_TYPE else repos.edge_types
    made = await types.get_by_slug(slug, scope=ContentFilter.everyone())
    assert made is not None
    (entry,) = await _entries(repos, kind, made.id)
    return entry


async def test_a_type_made_by_naming_it_on_a_new_item_is_recorded_with_its_cause() -> (
    None
):
    """Typing an unknown name on a new item creates the type, and says why."""
    repos = build_in_memory_graph_repos()
    await CreateNode(create_in_memory_graph_uow(repos), GUARD).handle(
        CreateNodeCommand(name="Alien", type="film", cause=ChangeCause.IMPORT),
        SYSTEM_ACTOR,
    )

    entry = await _type_entry(repos, SubjectKind.NODE_TYPE, "film")

    assert entry.kind is HistoryKind.TYPE_CREATED
    assert entry.cause is ChangeCause.IMPORT
    assert entry.changes["label"] == {"new": "film"}


async def test_a_type_made_by_naming_it_on_an_existing_item_is_recorded() -> None:
    """Giving an item a type that does not exist yet creates and records it."""
    repos = build_in_memory_graph_repos()
    uow = create_in_memory_graph_uow(repos)
    node = await CreateNode(uow, GUARD).handle(
        CreateNodeCommand(name="Alien"), SYSTEM_ACTOR
    )
    await UpdateNode(uow, GUARD).handle(
        UpdateNodeCommand(node_id=node.id, type="film"), SYSTEM_ACTOR
    )

    entry = await _type_entry(repos, SubjectKind.NODE_TYPE, "film")

    assert entry.kind is HistoryKind.TYPE_CREATED


async def test_a_connection_type_made_by_connecting_is_recorded() -> None:
    """Connecting with a new name creates the connection type, one or many."""
    repos = build_in_memory_graph_repos()
    uow = create_in_memory_graph_uow(repos)
    a, b, c = [
        await CreateNode(uow, GUARD).handle(CreateNodeCommand(name=n), SYSTEM_ACTOR)
        for n in "abc"
    ]
    await CreateEdge(uow, GUARD).handle(
        CreateEdgeCommand(source_id=a.id, target_id=b.id, type="sequel-of"),
        SYSTEM_ACTOR,
    )
    await CreateEdges(uow, GUARD).handle(
        CreateEdgesCommand(source_id=a.id, target_ids=[c.id], type="remake-of"),
        SYSTEM_ACTOR,
    )

    for slug in ("sequel-of", "remake-of"):
        entry = await _type_entry(repos, SubjectKind.EDGE_TYPE, slug)
        assert entry.kind is HistoryKind.TYPE_CREATED


async def test_a_type_made_by_an_import_says_so() -> None:
    """Both kinds of type carry the cause they were created with."""
    repos = build_in_memory_graph_repos()
    uow = create_in_memory_graph_uow(repos)
    await CreateNodeType(uow, GUARD).handle(
        CreateNodeTypeCommand(slug="film", label="Film", cause=ChangeCause.IMPORT),
        SYSTEM_ACTOR,
    )
    await CreateEdgeType(uow, GUARD).handle(
        CreateEdgeTypeCommand(slug="sequel", label="Sequel", cause=ChangeCause.IMPORT),
        SYSTEM_ACTOR,
    )

    for kind, slug in (
        (SubjectKind.NODE_TYPE, "film"),
        (SubjectKind.EDGE_TYPE, "sequel"),
    ):
        assert (await _type_entry(repos, kind, slug)).cause is ChangeCause.IMPORT
