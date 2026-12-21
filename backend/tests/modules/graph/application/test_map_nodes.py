import uuid

import pytest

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
from app.modules.graph.application.map_nodes import MapNodes, MapNodesQuery
from app.modules.graph.domain.location import Box
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import InvalidQueryError
from app.modules.graph.ports.item_covers import CoverThumbnail
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR

WORLD = Box(south=-90, west=-180, north=90, east=180)
OWNER = uuid.UUID(int=1)
QUERY = {"v": 1}


class _Covers:
    async def thumbnails(
        self, item_ids: list[uuid.UUID], _actor: object
    ) -> dict[uuid.UUID, CoverThumbnail]:
        return {
            item_id: CoverThumbnail(url=f"/thumb/{item_id}") for item_id in item_ids
        }


async def _use_case(**options: object) -> tuple[MapNodes, Node]:
    repos = GraphRepos(
        nodes=InMemoryNodeRepository(),
        edges=InMemoryEdgeRepository(),
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
    )
    placed = Node.create(
        owner_id=OWNER, name="placed", attributes={"where": {"lat": 1, "lon": 1}}
    )
    await repos.nodes.add(placed)
    for name in ("bare", "also bare"):
        await repos.nodes.add(Node.create(owner_id=OWNER, name=name))
    return MapNodes(repos, InMemoryAccessGuard(), **options), placed  # type: ignore[arg-type]


async def test_groups_come_with_their_items_covers_and_the_unplaced_count() -> None:
    """A lone place names its item and its picture."""
    use_case, placed = await _use_case(item_covers=_Covers())

    result = await use_case.handle(MapNodesQuery(query=QUERY, area=WORLD), SYSTEM_ACTOR)

    assert [g.node_ids for g in result.groups] == [(placed.id,)]
    assert list(result.nodes) == [placed.id]
    assert result.covers == {placed.id: f"/thumb/{placed.id}"}
    assert (result.unplaced, result.unplaced_capped) == (2, False)


async def test_an_empty_area_names_no_items_and_the_unplaced_count_is_capped() -> None:
    """Counting stops at the cap and says so."""
    use_case, _ = await _use_case(unplaced_cap=1, item_covers=_Covers())
    nowhere = Box(south=50, west=50, north=60, east=60)

    result = await use_case.handle(
        MapNodesQuery(query=QUERY, area=nowhere), SYSTEM_ACTOR
    )

    assert (result.groups, result.nodes, result.covers) == ([], {}, {})
    assert (result.unplaced, result.unplaced_capped) == (1, True)


@pytest.mark.parametrize(
    ("area", "columns"),
    [
        (WORLD, 0),
        (WORLD, 33),
        (Box(south=2, west=0, north=1, east=1), 8),
        (Box(south=-91, west=0, north=1, east=1), 8),
        (Box(south=0, west=-181, north=1, east=1), 8),
        (Box(south=0, west=0, north=1, east=181), 8),
    ],
)
async def test_a_bad_area_or_grid_is_refused(area: Box, columns: int) -> None:
    """The map asks only for parts of the world, in a bounded grid."""
    use_case, _ = await _use_case()

    with pytest.raises(InvalidQueryError):
        await use_case.handle(
            MapNodesQuery(query=QUERY, area=area, columns=columns), SYSTEM_ACTOR
        )
