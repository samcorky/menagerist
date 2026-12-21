"""Where the items a search finds are, grouped for a map."""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date  # noqa: TC003
from typing import TYPE_CHECKING, Any, ClassVar

import structlog

from app.modules.graph.application.permissions import GraphPermission
from app.modules.graph.application.prepare_query import prepare_query, utc_today
from app.modules.graph.domain.location import Box, PointField, PointGroup, grid_cell
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import InvalidQueryError, QueryWarning
from app.modules.graph.ports.item_covers import ItemCovers  # noqa: TC001
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access import Access, Content

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.shared_kernel.actor import Actor  # noqa: TC001
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard

logger = structlog.get_logger()

# At most this many squares along the longer side, so at most its square of groups.
MAX_COLUMNS = 32
# Items with no place are counted up to here.
UNPLACED_CAP = 1000


@dataclass(kw_only=True)
class MapNodesQuery:
    """A condition tree (as JSON), the part of the world shown and how fine to group."""

    query: Mapping[str, Any]
    area: Box
    columns: int = 16
    field: PointField | None = None


@dataclass(frozen=True)
class MapNodesResult:
    """The groups in the area, and how many matching items have no place at all.

    `nodes` holds every item the groups name.
    """

    groups: list[PointGroup]
    nodes: dict[uuid.UUID, Node]
    unplaced: int
    unplaced_capped: bool
    warnings: list[QueryWarning]
    covers: dict[uuid.UUID, str] = field(default_factory=dict)


def _check_area(area: Box) -> None:
    if not -90 <= area.south <= area.north <= 90:
        raise InvalidQueryError(
            "South and north must be latitudes, south first.", path="area"
        )
    if not (-180 <= area.west <= 180 and -180 <= area.east <= 180):
        raise InvalidQueryError("West and east must be longitudes.", path="area")


class MapNodes(QueryHandler[GraphRepos, MapNodesQuery, MapNodesResult]):
    """Group the places of the items a condition tree matches."""

    access: ClassVar[Access] = Content(GraphPermission.ITEM_READ)

    def __init__(
        self,
        repos: GraphRepos,
        guard: AccessGuard,
        today: Callable[[], date] = utc_today,
        unplaced_cap: int = UNPLACED_CAP,
        item_covers: ItemCovers | None = None,
    ) -> None:
        super().__init__(repos, guard)
        self._item_covers = item_covers
        self._today = today
        self._unplaced_cap = unplaced_cap

    async def _handle(self, query: MapNodesQuery, actor: Actor) -> MapNodesResult:
        """Return the matching places in the area, grouped.

        Raises:
            InvalidQueryError: For a malformed query, area or number of columns.
        """
        if not 1 <= query.columns <= MAX_COLUMNS:
            raise InvalidQueryError(
                f"The columns must be 1 to {MAX_COLUMNS}.", path="columns"
            )
        _check_area(query.area)
        scope = self.scope(actor)
        resolved, warnings = await prepare_query(
            self._repos, query.query, self._today(), scope=scope
        )
        groups = await self._repos.nodes.map_points(
            scope=scope,
            resolved=resolved,
            area=query.area,
            cell=grid_cell(query.area, query.columns),
            field=query.field,
        )
        unplaced = await self._repos.nodes.count_unplaced(
            scope=scope,
            resolved=resolved,
            field=query.field,
            limit=self._unplaced_cap + 1,
        )
        ids = list({node_id for group in groups for node_id in group.node_ids})
        named = (
            await self._repos.nodes.list(
                scope=scope, after=None, limit=len(ids), ids=ids
            )
            if ids
            else []
        )
        covers = (
            await self._item_covers.thumbnails([node.id for node in named], actor)
            if self._item_covers is not None and named
            else {}
        )
        logger.debug("places mapped", groups=len(groups))
        return MapNodesResult(
            groups=groups,
            nodes={node.id: node for node in named},
            unplaced=min(unplaced, self._unplaced_cap),
            unplaced_capped=unplaced > self._unplaced_cap,
            warnings=warnings,
            covers={node_id: cover.url for node_id, cover in covers.items()},
        )
