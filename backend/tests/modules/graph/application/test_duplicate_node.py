import uuid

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
from app.modules.graph.application.duplicate_node import (
    DuplicateNode,
    DuplicateNodeCommand,
)
from app.modules.graph.application.preview_duplicate import (
    PreviewDuplicate,
    PreviewDuplicateQuery,
)
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.errors import NodeNotFoundError, NodeTypeNotFoundError
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR, Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork


class _Companions:
    """Records what the duplicate asked other modules to copy."""

    def __init__(self) -> None:
        self.media: list[tuple[uuid.UUID, uuid.UUID, bool, bool]] = []
        self.collections: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def copy_media(
        self,
        source_id: uuid.UUID,
        target_id: uuid.UUID,
        *,
        attachments: bool,
        cover: bool,
        actor: Actor,
    ) -> None:
        self.media.append((source_id, target_id, attachments, cover))

    async def copy_collections(
        self, source_id: uuid.UUID, target_id: uuid.UUID, *, actor: Actor
    ) -> None:
        self.collections.append((source_id, target_id))


def _setup() -> tuple[
    DuplicateNode, InMemoryUnitOfWork[GraphRepos], GraphRepos, _Companions
]:
    repos = GraphRepos(
        nodes=InMemoryNodeRepository(),
        edges=InMemoryEdgeRepository(),
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
    )
    uow = InMemoryUnitOfWork(repos)
    companions = _Companions()
    return DuplicateNode(uow, InMemoryAccessGuard(), companions), uow, repos, companions


async def _source(repos: GraphRepos) -> Node:
    node = Node.create(
        owner_id=SYSTEM_ACTOR.id,
        name="Alien",
        type="film",
        description="Sci-fi horror",
        attributes={"year": 1979, "cast": ["Weaver"]},
        tags=["scary", "classic"],
        extra_schema={"properties": {"edition": {"type": "string"}}},
    )
    await repos.nodes.add(node)
    return node


async def test_duplicate_copies_fields_and_tags_into_a_new_item() -> None:
    """The copy has the original's content, its own identity and the new name."""
    use_case, uow, repos, _ = _setup()
    source = await _source(repos)

    copy = await use_case.handle(
        DuplicateNodeCommand(node_id=source.id, name="Alien (director's cut)"),
        SYSTEM_ACTOR,
    )

    assert copy.id != source.id
    assert copy.name == "Alien (director's cut)"
    assert copy.type == "film"
    assert copy.description == "Sci-fi horror"
    assert copy.attributes == source.attributes
    assert copy.tags == ["scary", "classic"]
    assert copy.extra_schema == source.extra_schema
    assert copy.owner_id == SYSTEM_ACTOR.id
    assert copy.favourite is False
    assert uow.committed is True
    stored = await repos.nodes.get(copy.id, scope=ContentFilter.everyone())
    assert stored is copy


async def test_duplicate_does_not_share_mutable_values_with_the_original() -> None:
    """Editing the copy's attributes later cannot change the original."""
    use_case, _, repos, _ = _setup()
    source = await _source(repos)

    copy = await use_case.handle(
        DuplicateNodeCommand(node_id=source.id, name="Alien 2"), SYSTEM_ACTOR
    )
    copy.attributes["cast"].append("Hurt")
    copy.tags.append("extra")

    assert source.attributes["cast"] == ["Weaver"]
    assert source.tags == ["scary", "classic"]


async def test_duplicate_copies_nothing_else_by_default() -> None:
    """Connections, media and collections stay behind unless asked for."""
    use_case, _, repos, companions = _setup()
    source = await _source(repos)
    other = Node.create(owner_id=SYSTEM_ACTOR.id, name="Ridley Scott")
    await repos.nodes.add(other)
    await repos.edges.add(
        Edge.create(
            owner_id=SYSTEM_ACTOR.id,
            source_id=source.id,
            target_id=other.id,
            type="directed-by",
        )
    )

    copy = await use_case.handle(
        DuplicateNodeCommand(node_id=source.id, name="Alien 2"), SYSTEM_ACTOR
    )

    assert (
        await repos.edges.list_for_node(
            copy.id, scope=ContentFilter.everyone(), after=None, limit=10
        )
        == []
    )
    assert companions.media == []
    assert companions.collections == []


async def test_duplicate_copies_connections_in_the_same_direction() -> None:
    """An outgoing and an incoming connection both move to the copy."""
    use_case, _, repos, _ = _setup()
    source = await _source(repos)
    director = Node.create(owner_id=SYSTEM_ACTOR.id, name="Ridley Scott")
    sequel = Node.create(owner_id=SYSTEM_ACTOR.id, name="Aliens")
    await repos.nodes.add(director)
    await repos.nodes.add(sequel)
    await repos.edges.add(
        Edge.create(
            owner_id=SYSTEM_ACTOR.id,
            source_id=source.id,
            target_id=director.id,
            type="directed-by",
            attributes={"year": 1979},
        )
    )
    await repos.edges.add(
        Edge.create(
            owner_id=SYSTEM_ACTOR.id,
            source_id=sequel.id,
            target_id=source.id,
            type="sequel-of",
        )
    )

    copy = await use_case.handle(
        DuplicateNodeCommand(
            node_id=source.id, name="Alien 2", copy_relationships=True
        ),
        SYSTEM_ACTOR,
    )

    edges = await repos.edges.list_for_node(
        copy.id, scope=ContentFilter.everyone(), after=None, limit=10
    )
    shape = {(e.source_id, e.target_id, e.type): e.attributes for e in edges}
    assert shape == {
        (copy.id, director.id, "directed-by"): {"year": 1979},
        (sequel.id, copy.id, "sequel-of"): {},
    }
    originals = await repos.edges.list_for_node(
        source.id, scope=ContentFilter.everyone(), after=None, limit=10
    )
    assert len(originals) == 2


async def test_duplicate_copies_more_connections_than_one_page() -> None:
    """Paging over the source's connections does not drop any."""
    use_case, _, repos, _ = _setup()
    source = await _source(repos)
    for i in range(205):
        other = Node.create(owner_id=SYSTEM_ACTOR.id, name=f"Item {i}")
        await repos.nodes.add(other)
        await repos.edges.add(
            Edge.create(
                owner_id=SYSTEM_ACTOR.id,
                source_id=source.id,
                target_id=other.id,
                type="related-to",
            )
        )

    copy = await use_case.handle(
        DuplicateNodeCommand(
            node_id=source.id, name="Alien 2", copy_relationships=True
        ),
        SYSTEM_ACTOR,
    )

    edges = await repos.edges.list_for_node(
        copy.id, scope=ContentFilter.everyone(), after=None, limit=500
    )
    assert len(edges) == 205


@pytest.mark.parametrize(
    ("copy_media", "copy_cover"), [(True, False), (False, True), (True, True)]
)
async def test_duplicate_asks_for_media_and_cover_separately(
    copy_media: bool, copy_cover: bool
) -> None:
    """Media and cover are passed on as independent choices."""
    use_case, _, repos, companions = _setup()
    source = await _source(repos)

    copy = await use_case.handle(
        DuplicateNodeCommand(
            node_id=source.id,
            name="Alien 2",
            copy_media=copy_media,
            copy_cover=copy_cover,
        ),
        SYSTEM_ACTOR,
    )

    assert companions.media == [(source.id, copy.id, copy_media, copy_cover)]


async def test_duplicate_asks_for_collections() -> None:
    """The collections choice reaches the collections module."""
    use_case, _, repos, companions = _setup()
    source = await _source(repos)

    copy = await use_case.handle(
        DuplicateNodeCommand(node_id=source.id, name="Alien 2", copy_collections=True),
        SYSTEM_ACTOR,
    )

    assert companions.collections == [(source.id, copy.id)]


async def test_duplicate_of_an_unknown_item_is_not_found() -> None:
    """A missing source is a not-found error and creates nothing."""
    use_case, uow, repos, _ = _setup()

    with pytest.raises(NodeNotFoundError):
        await use_case.handle(
            DuplicateNodeCommand(node_id=uuid.uuid7(), name="Nothing"), SYSTEM_ACTOR
        )

    assert uow.committed is False
    assert await repos.nodes.count(scope=ContentFilter.everyone()) == 0


async def _types(repos: GraphRepos) -> None:
    """A signature type, and a person type sharing two of its field keys."""
    schemas = {
        "signature": {
            "type": "object",
            "properties": {
                "born": {"type": "string", "title": "Born"},
                "year": {"type": "string", "title": "Year signed"},
                "ink": {"type": "string", "title": "Ink"},
            },
        },
        "person": {
            "type": "object",
            "properties": {
                "born": {"type": "string"},
                "year": {"type": "number"},
                "nickname": {"type": "string"},
                "gone": {"type": "string", "x-menagerist": {"archived": True}},
            },
        },
    }
    for slug, schema in schemas.items():
        await repos.node_types.add(
            NodeType.create(
                owner_id=SYSTEM_ACTOR.id,
                slug=slug,
                label=slug.title(),
                attributes_schema=schema,
            )
        )


async def _signature(repos: GraphRepos) -> Node:
    await _types(repos)
    node = Node.create(
        owner_id=SYSTEM_ACTOR.id,
        name="Keanu Reeves",
        type="signature",
        description="Signed photo",
        attributes={
            "born": "Beirut",
            "year": "2019",
            "ink": "silver",
            "nickname": "Neo",
            "gone": "x",
            "empty": "",
        },
        tags=["film"],
        extra_schema={
            "type": "object",
            "properties": {
                "nickname": {"type": "string", "title": "Called"},
                "empty": {"type": "string"},
            },
        },
    )
    await repos.nodes.add(node)
    return node


async def test_duplicate_as_another_type_takes_only_what_fits_its_fields() -> None:
    """A value carries over where the new type has a field it is valid for."""
    use_case, _, repos, _ = _setup()
    source = await _signature(repos)

    copy = await use_case.handle(
        DuplicateNodeCommand(node_id=source.id, name="Keanu Reeves", type="Person"),
        SYSTEM_ACTOR,
    )

    assert copy.type == "person"
    assert copy.attributes == {"born": "Beirut", "nickname": "Neo"}
    assert copy.extra_schema is None
    assert copy.description == "Signed photo"
    assert copy.tags == ["film"]


async def test_duplicate_as_another_type_can_keep_the_rest() -> None:
    """Everything comes too, less own fields the new type already defines."""
    use_case, _, repos, _ = _setup()
    source = await _signature(repos)

    copy = await use_case.handle(
        DuplicateNodeCommand(
            node_id=source.id, name="K", type="person", keep_unmatched=True
        ),
        SYSTEM_ACTOR,
    )

    assert copy.attributes == source.attributes
    assert copy.extra_schema is not None
    assert list(copy.extra_schema["properties"]) == ["empty"]
    assert source.extra_schema is not None
    assert list(source.extra_schema["properties"]) == ["nickname", "empty"]


async def test_duplicate_as_no_type_leaves_every_value_behind() -> None:
    """With no type there are no fields for the values to go to."""
    use_case, _, repos, _ = _setup()
    source = await _signature(repos)

    copy = await use_case.handle(
        DuplicateNodeCommand(node_id=source.id, name="K", clear_type=True),
        SYSTEM_ACTOR,
    )

    assert copy.type is None
    assert copy.attributes == {}


async def test_duplicate_naming_its_own_type_copies_everything() -> None:
    """Choosing the type it already has is not a change."""
    use_case, _, repos, _ = _setup()
    source = await _signature(repos)

    copy = await use_case.handle(
        DuplicateNodeCommand(node_id=source.id, name="K", type="signature"),
        SYSTEM_ACTOR,
    )

    assert copy.attributes == source.attributes
    assert copy.extra_schema == source.extra_schema


async def test_duplicate_as_a_type_that_does_not_exist_is_refused() -> None:
    """A copy never creates a type."""
    use_case, uow, repos, _ = _setup()
    source = await _signature(repos)

    with pytest.raises(NodeTypeNotFoundError):
        await use_case.handle(
            DuplicateNodeCommand(node_id=source.id, name="K", type="robot"),
            SYSTEM_ACTOR,
        )

    assert uow.committed is False


async def test_duplicate_as_another_type_skips_connections_it_cannot_have() -> None:
    """A connection limited to the old type is not repeated on the copy."""
    use_case, _, repos, _ = _setup()
    source = await _signature(repos)
    other = Node.create(owner_id=SYSTEM_ACTOR.id, name="Album")
    await repos.nodes.add(other)
    await repos.edge_types.add(
        EdgeType.create(
            owner_id=SYSTEM_ACTOR.id,
            slug="signature-in",
            label="In",
            source_types=["signature"],
        )
    )
    for slug in ("signature-in", "kept-with"):
        await repos.edges.add(
            Edge.create(
                owner_id=SYSTEM_ACTOR.id,
                source_id=source.id,
                target_id=other.id,
                type=slug,
            )
        )

    copy = await use_case.handle(
        DuplicateNodeCommand(
            node_id=source.id, name="K", type="person", copy_relationships=True
        ),
        SYSTEM_ACTOR,
    )

    edges = await repos.edges.list_for_node(
        copy.id, scope=ContentFilter.everyone(), after=None, limit=10
    )
    assert [e.type for e in edges] == ["kept-with"]


async def test_preview_names_what_would_be_left_behind() -> None:
    """Each value that would not come, by the name its field has now."""
    _, _, repos, _ = _setup()
    source = await _signature(repos)
    query = PreviewDuplicate(repos, InMemoryAccessGuard())

    preview = await query.handle(
        PreviewDuplicateQuery(node_id=source.id, type="person"), SYSTEM_ACTOR
    )

    assert [(f.key, f.label) for f in preview.left_behind] == [
        ("year", "Year signed"),
        ("ink", "Ink"),
        ("gone", "gone"),
    ]


async def test_preview_of_the_same_type_leaves_nothing_behind() -> None:
    """Without a change of type everything is copied."""
    _, _, repos, _ = _setup()
    source = await _signature(repos)
    query = PreviewDuplicate(repos, InMemoryAccessGuard())

    preview = await query.handle(
        PreviewDuplicateQuery(node_id=source.id, type="signature"), SYSTEM_ACTOR
    )

    assert preview.left_behind == ()


async def test_preview_of_an_unknown_item_is_refused() -> None:
    """A missing item is reported as not found."""
    _, _, repos, _ = _setup()
    query = PreviewDuplicate(repos, InMemoryAccessGuard())

    with pytest.raises(NodeNotFoundError):
        await query.handle(PreviewDuplicateQuery(node_id=uuid.uuid7()), SYSTEM_ACTOR)


@pytest.mark.parametrize("keep", [True, False])
async def test_duplicate_gives_an_untyped_item_a_type(keep: bool) -> None:
    """With no old type or own fields, values are matched on the new type alone."""
    use_case, _, repos, _ = _setup()
    await _types(repos)
    source = Node.create(
        owner_id=SYSTEM_ACTOR.id, name="K", attributes={"born": "Beirut", "x": 1}
    )
    await repos.nodes.add(source)

    copy = await use_case.handle(
        DuplicateNodeCommand(
            node_id=source.id, name="K", type="person", keep_unmatched=keep
        ),
        SYSTEM_ACTOR,
    )

    assert copy.type == "person"
    assert copy.extra_schema is None
    assert copy.attributes == (source.attributes if keep else {"born": "Beirut"})


async def test_duplicate_keeping_the_rest_leaves_own_fields_that_do_not_clash() -> None:
    """Own fields the new type does not define come across untouched."""
    use_case, _, repos, _ = _setup()
    await _types(repos)
    source = await _source(repos)

    copy = await use_case.handle(
        DuplicateNodeCommand(
            node_id=source.id, name="K", type="person", keep_unmatched=True
        ),
        SYSTEM_ACTOR,
    )

    assert copy.extra_schema == source.extra_schema
    assert copy.extra_schema is not source.extra_schema
