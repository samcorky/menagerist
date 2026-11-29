"""The `type` filter of the node list, one slug or several, in both adapters."""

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
from app.shared_kernel.paging import PageRequest

if TYPE_CHECKING:
    from app.modules.graph.ports.node_repository import NodeRepository

OWNER = uuid.UUID(int=101)
SCOPE = ContentFilter.of(OWNER)


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def repository(request: pytest.FixtureRequest) -> NodeRepository:
    """The same scenarios run against both adapters."""
    if request.param == "in_memory":
        return InMemoryNodeRepository()
    return SqlAlchemyNodeRepository(request.getfixturevalue("db_session"))


async def _seed(repository: NodeRepository) -> NodeRepository:
    """One item of each type: a parent, two subtypes and an unrelated type."""
    for slug in ("coin", "banknote", "money", "film"):
        await repository.add(Node.create(owner_id=OWNER, name=slug, type=slug))
    return repository


CASES = [
    pytest.param("coin", ["coin"], id="one slug"),
    pytest.param(
        ("money", "coin", "banknote"), ["banknote", "coin", "money"], id="family"
    ),
    pytest.param(["film"], ["film"], id="a list of one"),
    pytest.param(("absent",), [], id="no match"),
]


@pytest.mark.parametrize(("type_filter", "expected"), CASES)
async def test_page_keeps_the_items_of_the_given_types(
    repository: NodeRepository, type_filter: str | tuple[str, ...], expected: list[str]
) -> None:
    """A page holds the items of the types named, one slug or several."""
    await _seed(repository)
    page = await repository.page(
        scope=SCOPE, page=PageRequest(limit=10), type=type_filter
    )

    assert sorted(node.name for node in page.items) == expected


@pytest.mark.parametrize(("type_filter", "expected"), CASES)
async def test_count_matches_the_page(
    repository: NodeRepository, type_filter: str | tuple[str, ...], expected: list[str]
) -> None:
    """The count agrees with the page."""
    await _seed(repository)

    assert await repository.count(scope=SCOPE, type=type_filter) == len(expected)


async def test_random_picks_from_the_given_types(
    repository: NodeRepository,
) -> None:
    """A random pick comes from the family."""
    await _seed(repository)
    picked = await repository.random(scope=SCOPE, type=("money", "coin"))

    assert picked is not None
    assert picked.type in {"money", "coin"}
