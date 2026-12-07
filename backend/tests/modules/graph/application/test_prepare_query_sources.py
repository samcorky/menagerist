"""prepare_query asks which sources are on only for a query about a source's picture."""

import uuid
from datetime import date

from app.modules.graph.adapters.persistence.in_memory_edge_repository import (
    InMemoryEdgeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_edge_type_repository import (
    InMemoryEdgeTypeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_external_conditions import (
    InMemoryExternalConditions,
)
from app.modules.graph.adapters.persistence.in_memory_node_repository import (
    InMemoryNodeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_type_repository import (
    InMemoryNodeTypeRepository,
)
from app.modules.graph.application.prepare_query import prepare_query
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.content_filter import ContentFilter

OWNER = uuid.UUID(int=1)
TODAY = date(2026, 12, 7)


class _Counting(InMemoryExternalConditions):
    def __init__(self) -> None:
        super().__init__()
        self.asked = 0

    async def enabled_sources(self) -> frozenset[str] | None:
        self.asked += 1
        return await super().enabled_sources()


def _repos(external: InMemoryExternalConditions | None) -> GraphRepos:
    return GraphRepos(
        nodes=InMemoryNodeRepository(external),
        edges=InMemoryEdgeRepository(),
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
        external=external,
    )


def _query(*children: dict[str, object]) -> dict[str, object]:
    return {"v": 1, "where": {"op": "and", "children": list(children)}, "sort": []}


async def test_a_query_about_a_source_picture_carries_the_sources_that_are_on() -> None:
    """They are read once and kept with the prepared query."""
    external = _Counting()
    external.enable_sources(["films"])

    resolved, _ = await prepare_query(
        _repos(external),
        _query({"kind": "source_picture", "mode": "has"}),
        TODAY,
        scope=ContentFilter.of(OWNER),
    )

    assert resolved.source_providers == frozenset({"films"})
    assert external.asked == 1


async def test_any_other_query_does_not_ask_which_sources_are_on() -> None:
    """Searching by name or by media costs nothing extra."""
    external = _Counting()

    resolved, _ = await prepare_query(
        _repos(external),
        _query({"kind": "media", "mode": "has"}, {"kind": "favourite", "value": True}),
        TODAY,
        scope=ContentFilter.of(OWNER),
    )

    assert resolved.source_providers is None
    assert external.asked == 0
