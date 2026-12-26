"""The views-to-graph bridge: is a saved filter usable."""

import uuid
from typing import Any

import pytest

from app.entrypoints.api.shared.bridges.view_filters import (
    GraphFilterChecker,
    get_filter_checker,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.domain.node_type import NodeType
from app.modules.views.domain.errors import InvalidViewError
from app.platform.database import get_session_factory
from app.shared_kernel.content_filter import ContentFilter

ME = ContentFilter.of(uuid.UUID(int=1))
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"rating": {"type": "number", "x-menagerist": {"kind": "rating"}}},
}


def _rated(key: str) -> dict[str, Any]:
    condition = {"kind": "field", "type": "film", "key": key, "op": ">=", "value": 3}
    return {"v": 1, "where": {"op": "and", "children": [condition]}}


async def test_a_filter_is_judged_as_a_search() -> None:
    """A field that has gone is a warning with its path; a broken query is refused."""
    repos = build_in_memory_graph_repos()
    await repos.node_types.add(
        NodeType.create(
            owner_id=uuid.UUID(int=1),
            slug="film",
            label="Film",
            attributes_schema=SCHEMA,
        )
    )
    checker = GraphFilterChecker(repos)

    assert await checker.check(_rated("rating"), ME) == []
    [warning] = await checker.check(_rated("gone"), ME)
    assert "children[0]" in warning.path
    with pytest.raises(InvalidViewError, match="where"):
        await checker.check({"v": 1, "where": 3}, ME)


@pytest.mark.integration
async def test_the_dependency_reads_the_real_tables() -> None:
    """It opens a session of its own for the check."""
    async for checker in get_filter_checker(get_session_factory()):
        [warning] = await checker.check(
            _rated("rating"), ContentFilter.of(uuid.uuid7())
        )
        assert warning.message
