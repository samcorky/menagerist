"""The request's lookup of item types, for enrichment."""

from typing import Annotated

from fastapi import Depends

from app.entrypoints.api.shared.bridges.graph_item_types import GraphItemTypes
from app.modules.graph.adapters.api.dependencies import get_graph_repos
from app.modules.graph.ports.unit_of_work import GraphRepos  # noqa: TC001

__all__ = ["GraphItemTypes", "get_enrichment_item_types"]


def get_enrichment_item_types(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
) -> GraphItemTypes:
    """Provide the type lookup for a request."""
    return GraphItemTypes(repos)
