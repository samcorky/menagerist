"""Both node repositories find the items already called each of a list of names."""

import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.graph.adapters.persistence.in_memory_node_repository import (
    InMemoryNodeRepository,
)
from app.modules.graph.adapters.persistence.node_repository import (
    SqlAlchemyNodeRepository,
)
from app.modules.graph.domain.node import Node
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from app.modules.graph.ports.node_repository import NodeRepository

ANN, BEN = uuid.UUID(int=1), uuid.UUID(int=2)


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def nodes(request: pytest.FixtureRequest) -> NodeRepository:
    """Either adapter, empty."""
    if request.param == "in_memory":
        return InMemoryNodeRepository()
    return SqlAlchemyNodeRepository(request.getfixturevalue("db_session"))


def _film(name: str, *, owner: uuid.UUID = ANN, type_: str = "film") -> Node:
    return Node.create(owner_id=owner, name=name, type=type_, attributes={})


async def test_a_name_finds_the_item_whatever_its_case_and_accents(
    nodes: NodeRepository,
) -> None:
    """Each name given maps to one of the person's live items of the type."""
    alien, amelie = _film("Alien"), _film("Amélie")
    gone = _film("Heat")
    gone.soft_delete()
    for node in (
        alien,
        amelie,
        gone,
        _film("Aliens"),
        _film("Brazil", type_="book"),
        _film("Brazil", owner=BEN),
    ):
        await nodes.add(node)

    found = await nodes.namesakes(
        "film",
        ["ALIEN", "amelie", "Heat", "Brazil", "Alien"],
        scope=ContentFilter.of(ANN),
    )

    assert found == {
        "ALIEN": (alien.id, "Alien"),
        "Alien": (alien.id, "Alien"),
        "amelie": (amelie.id, "Amélie"),
    }


async def test_of_two_items_with_the_name_the_first_is_named(
    nodes: NodeRepository,
) -> None:
    """Several with one name give the one with the lowest id; no names, nothing."""
    first, second = _film("Dune"), _film("dune")
    for node in (second, first):
        await nodes.add(node)
    scope = ContentFilter.of(ANN)
    lowest = min((first, second), key=lambda n: n.id)

    assert await nodes.namesakes("film", ["Dune"], scope=scope) == {
        "Dune": (lowest.id, lowest.name)
    }
    assert await nodes.namesakes("film", [], scope=scope) == {}
