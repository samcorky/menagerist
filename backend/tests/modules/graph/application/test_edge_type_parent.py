"""A connection type may be a subtype of one top-level connection type."""

import uuid
from typing import Any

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
from app.modules.graph.application.create_edge_type import (
    CreateEdgeType,
    CreateEdgeTypeCommand,
)
from app.modules.graph.application.delete_edge_type import (
    DeleteEdgeType,
    DeleteEdgeTypeCommand,
)
from app.modules.graph.application.update_edge_type import (
    UpdateEdgeType,
    UpdateEdgeTypeCommand,
)
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.errors import (
    EdgeTypeHasSubtypesError,
    InvalidParentTypeError,
)
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ValidationError
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork


def _schema(*keys: str) -> dict[str, Any]:
    return {"type": "object", "properties": {key: {"type": "string"} for key in keys}}


class _World:
    def __init__(self) -> None:
        self.repos = GraphRepos(
            nodes=InMemoryNodeRepository(),
            edges=InMemoryEdgeRepository(),
            node_types=InMemoryNodeTypeRepository(),
            edge_types=InMemoryEdgeTypeRepository(),
        )
        self.uow = InMemoryUnitOfWork(self.repos)

    async def make(self, slug: str, **fields: Any) -> EdgeType:  # noqa: ANN401
        command = CreateEdgeTypeCommand(slug=slug, label=slug.title(), **fields)
        return await CreateEdgeType(self.uow, get_access_guard()).handle(
            command, SYSTEM_ACTOR
        )

    async def change(self, edge_type: EdgeType, **fields: Any) -> EdgeType:  # noqa: ANN401
        command = UpdateEdgeTypeCommand(edge_type_id=edge_type.id, **fields)
        return await UpdateEdgeType(self.uow, get_access_guard()).handle(
            command, SYSTEM_ACTOR
        )

    async def remove(self, edge_type: EdgeType) -> None:
        await DeleteEdgeType(self.uow, get_access_guard()).handle(
            DeleteEdgeTypeCommand(edge_type_id=edge_type.id), SYSTEM_ACTOR
        )


def test_a_connection_type_cannot_be_its_own_parent() -> None:
    """The domain refuses it however it is made."""
    with pytest.raises(ValidationError):
        EdgeType.create(
            owner_id=uuid.uuid4(), slug="family", label="Family", parent="family"
        )


async def test_a_subtype_names_its_parent_and_keeps_its_own_direction() -> None:
    """Partner of has none, though its family does."""
    world = _World()
    await world.make("family")

    partner = await world.make("partner-of", parent="Family", directional=False)

    assert (partner.parent, partner.directional) == ("family", False)


@pytest.mark.parametrize(
    ("slug", "parent", "words"),
    [
        ("sibling-of", "missing", "not found"),
        ("sibling-of", "sibling-of", "its own parent"),
        ("sibling-of", "parent-of", "only one level"),
    ],
)
async def test_a_parent_must_be_a_top_level_type_that_exists(
    slug: str, parent: str, words: str
) -> None:
    """One level only."""
    world = _World()
    await world.make("family")
    await world.make("parent-of", parent="family")

    with pytest.raises(InvalidParentTypeError, match=words):
        await world.make(slug, parent=parent)


async def test_a_subtype_may_not_reuse_its_parents_field() -> None:
    """One key keeps one definition, at creation and on a later change."""
    world = _World()
    family = await world.make("family", attributes_schema=_schema("since"))
    with pytest.raises(InvalidParentTypeError, match="since"):
        await world.make(
            "partner-of", parent="family", attributes_schema=_schema("since")
        )
    partner = await world.make(
        "partner-of", parent="family", attributes_schema=_schema("until")
    )

    with pytest.raises(InvalidParentTypeError, match="since"):
        await world.change(partner, attributes_schema=_schema("since"))
    with pytest.raises(InvalidParentTypeError, match="until"):
        await world.change(family, attributes_schema=_schema("since", "until"))


async def test_a_type_with_subtypes_cannot_become_one() -> None:
    """That would make two levels."""
    world = _World()
    family = await world.make("family")
    await world.make("parent-of", parent="family")
    await world.make("relations")

    with pytest.raises(InvalidParentTypeError, match="has subtypes"):
        await world.change(family, parent="relations")


async def test_the_parent_can_be_set_and_cleared() -> None:
    """Existing connections are not touched."""
    world = _World()
    await world.make("family")
    partner = await world.make("partner-of")

    assert (await world.change(partner, parent="family")).parent == "family"
    assert (await world.change(partner, label="Partner")).parent == "family"
    assert (await world.change(partner, clear_parent=True)).parent is None


async def test_a_parent_with_subtypes_cannot_be_deleted() -> None:
    """Its subtypes can, and then it can."""
    world = _World()
    family = await world.make("family")
    child = await world.make("parent-of", parent="family")

    with pytest.raises(EdgeTypeHasSubtypesError, match="parent-of"):
        await world.remove(family)
    await world.remove(child)
    await world.remove(family)

    assert (
        await world.repos.edge_types.list_subtypes(
            "family", scope=ContentFilter.everyone()
        )
        == []
    )


async def test_a_parents_fields_may_change_where_no_subtype_has_them() -> None:
    """Every subtype is checked, and none clashes."""
    world = _World()
    family = await world.make("family")
    await world.make("partner-of", parent="family", attributes_schema=_schema("until"))
    await world.make("parent-of", parent="family")

    changed = await world.change(family, attributes_schema=_schema("since"))

    assert changed.attributes_schema == _schema("since")
