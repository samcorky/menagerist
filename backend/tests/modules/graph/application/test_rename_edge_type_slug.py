import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.application.update_edge_type import (
    UpdateEdgeType,
    UpdateEdgeTypeCommand,
)
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.errors import EdgeTypeSlugConflictError
from app.modules.graph.domain.query import rename_relationship
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ValidationError
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any

    from app.modules.graph.ports.unit_of_work import GraphRepos

ME = SYSTEM_ACTOR.id
OTHER = uuid.uuid7()
EVERYONE = ContentFilter.everyone()


class _Stored:
    """One stored search, rewritten in place."""

    def __init__(self, search: object, connection_search: object = None) -> None:
        self.search = search
        self.connection_search = connection_search
        self.scope: ContentFilter | None = None

    async def rewrite(
        self,
        change: Callable[[Any], Any],
        *,
        scope: ContentFilter,
        connection_change: Callable[[Any], Any] | None = None,
    ) -> None:
        self.scope = scope
        self.search = change(self.search)
        if connection_change is not None:
            self.connection_search = connection_change(self.connection_search)


async def _type(
    repos: GraphRepos, slug: str, *, owner: uuid.UUID = ME, parent: str | None = None
) -> EdgeType:
    edge_type = EdgeType.create(owner_id=owner, slug=slug, label=slug, parent=parent)
    await repos.edge_types.add(edge_type)
    return edge_type


async def _edge(repos: GraphRepos, slug: str, *, owner: uuid.UUID = ME) -> Edge:
    edge = Edge.create(
        owner_id=owner, source_id=uuid.uuid7(), target_id=uuid.uuid7(), type=slug
    )
    await repos.edges.add(edge)
    return edge


async def _rename(repos: GraphRepos, edge_type: EdgeType, slug: str) -> EdgeType:
    use_case = UpdateEdgeType(InMemoryUnitOfWork(repos), InMemoryAccessGuard())
    return await use_case.handle(
        UpdateEdgeTypeCommand(edge_type_id=edge_type.id, slug=slug), SYSTEM_ACTOR
    )


async def test_a_rename_takes_connections_subtypes_and_searches_with_it() -> None:
    """Everything of the owner's that named the old slug names the new one."""
    repos = build_in_memory_graph_repos()
    stored = _Stored(
        {"kind": "connection", "relationship": "wrote"},
        {"kind": "type", "in": ["wrote"]},
    )
    repos.stored_queries = stored
    edge_type = await _type(repos, "wrote")
    child = await _type(repos, "co-wrote", parent="wrote")
    mine = await _edge(repos, "wrote")
    deleted = await _edge(repos, "wrote")
    deleted.soft_delete()
    other_type = await _type(repos, "wrote", owner=OTHER)
    theirs = await _edge(repos, "wrote", owner=OTHER)

    renamed = await _rename(repos, edge_type, "Written by")

    assert str(renamed.slug) == "written-by"
    assert (mine.type, deleted.type) == ("written-by", "written-by")
    assert child.parent == "written-by"
    assert stored.search == {"kind": "connection", "relationship": "written-by"}
    assert stored.connection_search == {"kind": "type", "in": ["written-by"]}
    assert stored.scope == ContentFilter.of(ME)
    assert theirs.type == "wrote"
    assert str(other_type.slug) == "wrote"


async def test_the_same_slug_changes_nothing() -> None:
    """A slug that normalises to the current one is not a change."""
    repos = build_in_memory_graph_repos()
    edge_type = await _type(repos, "wrote")
    before = edge_type.updated_at

    renamed = await _rename(repos, edge_type, "Wrote")

    assert renamed.updated_at == before


@pytest.mark.parametrize("taken_by", ["type", "connection"])
async def test_a_slug_in_use_is_refused(taken_by: str) -> None:
    """Another type, or connections of that name, hold it."""
    repos = build_in_memory_graph_repos()
    edge_type = await _type(repos, "wrote")
    if taken_by == "type":
        await _type(repos, "made")
    else:
        await _edge(repos, "made")

    with pytest.raises(EdgeTypeSlugConflictError):
        await _rename(repos, edge_type, "made")

    assert str(edge_type.slug) == "wrote"


async def test_a_slug_with_nothing_usable_is_refused() -> None:
    """Punctuation alone is not a slug."""
    repos = build_in_memory_graph_repos()
    edge_type = await _type(repos, "wrote")

    with pytest.raises(ValidationError):
        await _rename(repos, edge_type, "***")


def test_only_searches_that_follow_a_relationship_are_renamed() -> None:
    """Other uses of the word, and other relationships, stay."""
    stored = {
        "all": [
            {"kind": "connection", "relationship": "a", "where": {"any": []}},
            {"by": "related", "relationship": "a"},
            {"kind": "field", "relationship": "a"},
            {"kind": "connection", "relationship": "b"},
        ]
    }

    renamed = rename_relationship(stored, "a", "z")

    assert [part["relationship"] for part in renamed["all"]] == ["z", "z", "a", "b"]
    assert rename_relationship(None, "a", "z") is None


def test_a_total_of_connections_follows_the_rename() -> None:
    """The field a total reads, or splits a place of, is the connection type's."""
    stored = [
        {"fn": "sum", "on": "connections", "type": "a", "key": "fee"},
        {
            "fn": "count",
            "on": "connections",
            "by": "country",
            "of": {"type": "a", "key": "at"},
        },
        {"fn": "sum", "on": "connections", "type": "b", "key": "fee"},
        {"fn": "sum", "type": "a", "key": "price"},
    ]

    renamed = rename_relationship(stored, "a", "z")

    assert renamed[0]["type"] == "z"
    assert renamed[1]["of"] == {"type": "z", "key": "at"}
    assert [renamed[2]["type"], renamed[3]["type"]] == ["b", "a"]


async def test_a_rename_works_where_no_searches_are_stored() -> None:
    """Repositories built without saved searches still rename."""
    repos = build_in_memory_graph_repos()
    edge_type = await _type(repos, "wrote")

    renamed = await _rename(repos, edge_type, "made")

    assert str(renamed.slug) == "made"
