"""What a connection subtype takes from its parent."""

from typing import TYPE_CHECKING, Any

import pytest

from app.entrypoints.api.shared.access_guard import get_access_guard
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
from app.modules.graph.application.create_edge import CreateEdge, CreateEdgeCommand
from app.modules.graph.application.create_edge_type import (
    CreateEdgeType,
    CreateEdgeTypeCommand,
)
from app.modules.graph.application.create_edges import CreateEdges, CreateEdgesCommand
from app.modules.graph.application.get_edge_type import GetEdgeType, GetEdgeTypeQuery
from app.modules.graph.application.list_edge_types import (
    ListEdgeTypes,
    ListEdgeTypesQuery,
)
from app.modules.graph.application.update_edge import UpdateEdge, UpdateEdgeCommand
from app.modules.graph.application.update_edge_type import (
    UpdateEdgeType,
    UpdateEdgeTypeCommand,
)
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.errors import (
    InvalidAttributesError,
    ItemTypeNotAllowedError,
)
from app.modules.graph.domain.node import Node
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork

if TYPE_CHECKING:
    import uuid


def _schema(*required: str) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {key: {"type": "string"} for key in required},
        "required": list(required),
    }


class _World:
    def __init__(self) -> None:
        self.repos = GraphRepos(
            nodes=InMemoryNodeRepository(),
            edges=InMemoryEdgeRepository(),
            node_types=InMemoryNodeTypeRepository(),
            edge_types=InMemoryEdgeTypeRepository(),
        )
        self.uow = InMemoryUnitOfWork(self.repos)
        self.guard = get_access_guard()

    async def item(self, name: str, kind: str) -> Node:
        node = Node.create(owner_id=SYSTEM_ACTOR.id, name=name, type=kind)
        await self.repos.nodes.add(node)
        return node

    async def kind(self, slug: str, **fields: Any) -> EdgeType:  # noqa: ANN401
        command = CreateEdgeTypeCommand(slug=slug, label=slug.title(), **fields)
        return await CreateEdgeType(self.uow, self.guard).handle(command, SYSTEM_ACTOR)

    async def connect(
        self, kind: str, source: Node, target: Node, **attributes: str | int
    ) -> uuid.UUID:
        command = CreateEdgeCommand(
            source_id=source.id, target_id=target.id, type=kind, attributes=attributes
        )
        edge = await CreateEdge(self.uow, self.guard).handle(command, SYSTEM_ACTOR)
        return edge.id

    async def family(self) -> None:
        await self.kind(
            "family",
            attributes_schema=_schema("since"),
            source_types=("person",),
            target_types=("person",),
        )


async def test_a_subtypes_connection_is_checked_against_its_parents_fields_too() -> (
    None
):
    """On one, many and a later change."""
    world = _World()
    await world.family()
    await world.kind("partner-of", parent="family", attributes_schema=_schema("how"))
    ann, bob = await world.item("Ann", "person"), await world.item("Bob", "person")
    wrong: dict[str, str | int] = {"how": "married", "since": 1999}

    with pytest.raises(InvalidAttributesError):
        await world.connect("partner-of", ann, bob, **wrong)
    with pytest.raises(InvalidAttributesError):
        await CreateEdges(world.uow, world.guard).handle(
            CreateEdgesCommand(
                source_id=ann.id,
                target_ids=[bob.id],
                type="partner-of",
                attributes=wrong,
            ),
            SYSTEM_ACTOR,
        )
    edge = await world.connect("partner-of", ann, bob, how="married", since="1999")
    with pytest.raises(InvalidAttributesError):
        await UpdateEdge(world.uow, world.guard).handle(
            UpdateEdgeCommand(edge_id=edge, attributes=wrong), SYSTEM_ACTOR
        )


async def test_a_subtype_takes_its_parents_limits_unless_it_sets_its_own() -> None:
    """Each end on its own."""
    world = _World()
    await world.family()
    await world.kind("sibling-of", parent="family")
    await world.kind("pet-of", parent="family", source_types=("pet",))
    ann, rex = await world.item("Ann", "person"), await world.item("Rex", "pet")

    with pytest.raises(ItemTypeNotAllowedError):
        await world.connect("sibling-of", rex, ann, since="1999")
    await world.connect("pet-of", rex, ann, since="1999")
    with pytest.raises(ItemTypeNotAllowedError):
        await world.connect("pet-of", rex, rex, since="1999")


async def test_a_subtype_reports_what_it_uses_beside_what_it_defines() -> None:
    """When made, read, listed and changed."""
    world = _World()
    await world.family()
    made = await world.kind("sibling-of", parent="family")

    read = await GetEdgeType(world.repos, world.guard).handle(
        GetEdgeTypeQuery(edge_type_id=made.id), SYSTEM_ACTOR
    )
    listed = await ListEdgeTypes(world.repos, world.guard).handle(
        ListEdgeTypesQuery(), SYSTEM_ACTOR
    )
    changed = await UpdateEdgeType(world.uow, world.guard).handle(
        UpdateEdgeTypeCommand(edge_type_id=made.id, label="Sibling"), SYSTEM_ACTOR
    )

    for found in (made, read, changed, *(t for t in listed.items if t.parent)):
        assert found.attributes_schema is None
        assert found.source_types == ()
        assert found.effective_source_types == ("person",)
        assert found.effective_target_types == ("person",)
        assert list((found.effective_schema or {})["properties"]) == ["since"]


async def test_a_parent_that_is_gone_leaves_a_subtype_with_its_own() -> None:
    """Such as one removed by an import."""
    world = _World()
    await world.repos.edge_types.add(
        EdgeType.create(
            owner_id=SYSTEM_ACTOR.id, slug="orphan", label="Orphan", parent="gone"
        )
    )
    ann, bob = await world.item("Ann", "person"), await world.item("Bob", "pet")

    await world.connect("orphan", ann, bob)
