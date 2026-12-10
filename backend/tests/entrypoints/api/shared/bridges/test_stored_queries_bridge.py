import uuid
from typing import TYPE_CHECKING

import pytest

from app.entrypoints.api.shared.bridges.stored_queries import (
    CollectionStoredQueries,
    build_command_graph_repos,
)
from app.modules.collections.adapters.persistence import (
    in_memory_collection_repository as in_memory,
)
from app.modules.collections.adapters.persistence.collection_repository import (
    SqlAlchemyCollectionRepository,
)
from app.modules.collections.domain.collection import Collection
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import rename_relationship
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.slug import Slug

if TYPE_CHECKING:
    from typing import Any

    from sqlalchemy.ext.asyncio import AsyncSession


def _search(relationship: str) -> dict[str, object]:
    return {"kind": "connection", "mode": "exists", "relationship": relationship}


def _smart(owner: uuid.UUID, name: str, relationship: str) -> Collection:
    return Collection.create(
        name=name,
        slug=Slug(f"{name}-{owner}"),
        owner_id=owner,
        definition=_search(relationship),
    )


def _change(stored: Any) -> Any:  # noqa: ANN401
    return rename_relationship(stored, "wrote", "written-by")


async def test_only_collections_the_change_alters_are_saved() -> None:
    """A search that follows the old name is saved, deleted ones included."""
    owner = uuid.uuid7()
    collections = in_memory.InMemoryCollectionRepository()
    named = _smart(owner, "Written", "wrote")
    other = _smart(owner, "Directed", "directed")
    gone = _smart(owner, "Gone", "wrote")
    gone.soft_delete()
    for collection in (named, other, gone):
        await collections.add(collection)
    before = other.updated_at

    await CollectionStoredQueries(collections).rewrite(
        _change, scope=ContentFilter.of(owner)
    )

    assert named.definition == _search("written-by")
    assert gone.definition == _search("written-by")
    assert (other.definition, other.updated_at) == (_search("directed"), before)


@pytest.mark.integration
async def test_a_rename_reaches_the_stored_rows(db_session: AsyncSession) -> None:
    """The SQL adapters move connections, subtypes and saved searches."""
    owner = uuid.uuid7()
    scope = ContentFilter.of(owner)
    repos = build_command_graph_repos(db_session)
    collections = SqlAlchemyCollectionRepository(db_session)
    ends = [Node.create(owner_id=owner, name=name) for name in ("a", "b")]
    for node in ends:
        await repos.nodes.add(node)
    child = EdgeType.create(
        owner_id=owner, slug="co-wrote", label="Co-wrote", parent="wrote"
    )
    await repos.edge_types.add(child)
    edge = Edge.create(
        owner_id=owner, source_id=ends[0].id, target_id=ends[1].id, type="wrote"
    )
    await repos.edges.add(edge)
    smart = _smart(owner, f"Written {owner}", "wrote")
    await collections.add(smart)
    await db_session.flush()

    assert await repos.edges.retype("wrote", "written-by", scope=scope) == 1
    await repos.edge_types.reparent("wrote", "written-by", scope=scope)
    assert repos.stored_queries is not None
    await repos.stored_queries.rewrite(_change, scope=scope)
    await db_session.flush()
    db_session.expire_all()

    moved = await repos.edges.get(edge.id, scope=scope)
    subtype = await repos.edge_types.get(child.id, scope=scope)
    saved = await collections.get(smart.id, scope=scope)
    assert moved is not None
    assert subtype is not None
    assert saved is not None
    assert (moved.type, subtype.parent) == ("written-by", "written-by")
    assert saved.definition == _search("written-by")
