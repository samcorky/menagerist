from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.shared_kernel.unit_of_work import UnitOfWork

if TYPE_CHECKING:
    from app.modules.graph.ports.area_repository import AreaRepository
    from app.modules.graph.ports.collection_definitions import CollectionDefinitions
    from app.modules.graph.ports.edge_repository import EdgeRepository
    from app.modules.graph.ports.edge_type_repository import EdgeTypeRepository
    from app.modules.graph.ports.external_conditions import ExternalConditions
    from app.modules.graph.ports.history_repository import HistoryRepository
    from app.modules.graph.ports.node_repository import NodeRepository
    from app.modules.graph.ports.node_type_repository import NodeTypeRepository
    from app.modules.graph.ports.stored_queries import StoredQueries
    from app.modules.graph.ports.timeline_repository import TimelineRepository


@dataclass(kw_only=True)
class GraphRepos:
    """The graph module's repository bundle."""

    nodes: "NodeRepository"
    edges: "EdgeRepository"
    node_types: "NodeTypeRepository"
    edge_types: "EdgeTypeRepository"
    # Without these, media and collection conditions match nothing and warn.
    external: "ExternalConditions | None" = None
    definitions: "CollectionDefinitions | None" = None
    # Without it no area is found; both builders in the adapter supply one.
    areas: "AreaRepository | None" = None
    # Without it no history is kept; both builders in the adapter supply one.
    history: "HistoryRepository | None" = None
    # For a rename that stored searches must follow; only the command builder has it.
    stored_queries: "StoredQueries | None" = None

    # Without it there is no timeline; both builders in the adapter supply one.
    timeline: "TimelineRepository | None" = None


GraphUnitOfWork = UnitOfWork[GraphRepos]
