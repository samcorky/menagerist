"""Finding which connection held the text a search found an item by."""

import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.application.connection_matches import (
    ConnectionMatch,
    find_connection_matches,
    scalars,
)
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.node import Node
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from app.modules.graph.ports.unit_of_work import GraphRepos

OWNER = uuid.UUID(int=1)
SCOPE = ContentFilter.of(OWNER)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, []),
        (True, []),
        ("a", ["a"]),
        (12, ["12"]),
        (1.5, ["1.5"]),
        ({"x": "a", "n": {"y": 2}, "keys-are-ignored": None}, ["a", "2"]),
        (["a", ["b", False], {"c": "d"}], ["a", "b", "d"]),
        (object(), []),
    ],
)
def test_scalars_are_the_text_and_numbers_inside_a_value(
    value: object, expected: list[str]
) -> None:
    """Keys, booleans and nulls are never text to search."""
    assert scalars(value) == expected


async def _joined(**edge_attributes: str | int) -> tuple[GraphRepos, Node, Node]:
    repos = build_in_memory_graph_repos()
    a = Node.create(owner_id=OWNER, name="Poster", type="thing")
    b = Node.create(owner_id=OWNER, name="Shop", type="thing")
    await repos.nodes.add(a)
    await repos.nodes.add(b)
    await repos.edges.add(
        Edge.create(
            owner_id=OWNER,
            source_id=a.id,
            target_id=b.id,
            type="bought-from",
            attributes=edge_attributes,
        )
    )
    return repos, a, b


async def test_a_blank_search_names_nothing() -> None:
    """There is no text to look for."""
    repos, a, b = await _joined(note="Signed")

    assert await find_connection_matches(repos, SCOPE, [a, b], "  ") == {}


async def test_a_connection_without_the_text_names_nothing() -> None:
    """Another connection's text is not this one's."""
    repos, a, b = await _joined(note="Plain")

    assert await find_connection_matches(repos, SCOPE, [a, b], "signed") == {}


async def test_the_first_connection_holding_the_text_is_named_from_either_end() -> None:
    """Each end names the item at the other."""
    repos, a, b = await _joined(note="Signed copy", price=9)

    found = await find_connection_matches(repos, SCOPE, [a, b], "signed")

    assert found == {
        a.id: ConnectionMatch(item="Shop", text="Signed copy"),
        b.id: ConnectionMatch(item="Poster", text="Signed copy"),
    }


async def test_an_other_end_that_is_gone_is_not_named() -> None:
    """A connection whose other item was deleted says nothing."""
    repos, a, b = await _joined(note="Signed copy")
    b.soft_delete()
    await repos.nodes.save(b)

    found = await find_connection_matches(repos, SCOPE, [a], "signed")

    assert found == {}
