"""Searching "in a collection" costs the same however many collections there are (#757).

Counted in SQL statements and statement size, not seconds, so the test does not depend
on the machine. Before the change a person with 1,000 collections ran about a thousand
statements, and an `IN` list of every collection id, on every such search.
"""

import uuid
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import event

from app.entrypoints.api.shared.bridges.collection_conditions import (
    build_search_graph_repos,
)
from app.modules.collections.adapters.persistence.collection_repository import (
    SqlAlchemyCollectionRepository,
)
from app.modules.collections.adapters.persistence.membership_repository import (
    SqlAlchemyMembershipRepository,
)
from app.modules.collections.domain.collection import Collection, Membership
from app.modules.graph.application.prepare_query import prepare_query
from app.modules.graph.domain.node import Node
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.slug import Slug

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 30, tzinfo=UTC)


def _where(mode: str) -> dict[str, object]:
    return {
        "v": 1,
        "where": {"op": "and", "children": [{"kind": "collection", "mode": mode}]},
    }


async def _cost(
    session: AsyncSession, owner: uuid.UUID, collections: int, mode: str
) -> tuple[int, int, set[str]]:
    """Statements run, the longest one, and the names found, for one search."""
    repos = build_search_graph_repos(session)
    shelves = SqlAlchemyCollectionRepository(session)
    memberships = SqlAlchemyMembershipRepository(session)
    items = []
    for name in ("on a shelf", "on no shelf"):
        node = Node.create(owner_id=owner, name=name)
        await repos.nodes.add(node)
        items.append(node)
    for n in range(collections):
        shelf = Collection.create(
            name=f"c{n}", slug=Slug(f"c{n}"), owner_id=owner, definition=None
        )
        await shelves.add(shelf)
        if n == 0:
            await memberships.add(
                Membership(collection_id=shelf.id, item_id=items[0].id, added_at=NOW)
            )
    await session.flush()

    statements: list[str] = []
    bind = session.get_bind()

    def record(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        statements.append(statement)

    event.listen(bind, "before_cursor_execute", record)
    try:
        scope = ContentFilter.of(owner)
        resolved, _ = await prepare_query(
            repos, _where(mode), date(2026, 11, 30), scope=scope
        )
        hits = await repos.nodes.search(
            scope=scope, resolved=resolved, after=None, limit=50
        )
    finally:
        event.remove(bind, "before_cursor_execute", record)
    return len(statements), max(len(s) for s in statements), {h.node.name for h in hits}


@pytest.mark.parametrize("mode", ["any", "none"])
async def test_the_cost_does_not_grow_with_the_number_of_collections(
    db_session: AsyncSession, mode: str
) -> None:
    """Hundreds of collections run as many statements as a handful, each as short."""
    small = await _cost(db_session, uuid.UUID(int=0x757), 3, mode)
    large = await _cost(db_session, uuid.UUID(int=0x758), 300, mode)

    assert large[0] <= small[0] + 2
    assert large[1] <= small[1] * 3
    assert large[0] < 20
    expected = {"on a shelf"} if mode == "any" else {"on no shelf"}
    assert large[2] == expected
