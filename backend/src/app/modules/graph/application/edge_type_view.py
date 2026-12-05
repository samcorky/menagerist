"""A connection type as it is read: linked options filled in, and what it inherits."""

from dataclasses import replace
from typing import TYPE_CHECKING

from app.modules.graph.application.choice_lists import resolve_choice_lists
from app.modules.graph.application.edge_type_parent import with_effective

if TYPE_CHECKING:
    from app.modules.graph.domain.edge_type import EdgeType
    from app.modules.graph.ports.choice_list_source import ChoiceListSource
    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.content_filter import ContentFilter


async def shown(
    repos: GraphRepos,
    edge_type: EdgeType,
    choice_lists: ChoiceListSource | None,
    *,
    scope: ContentFilter,
) -> EdgeType:
    """`edge_type` for a read; the same object when there is nothing to add."""
    used = await with_effective(repos, edge_type, scope=scope)
    own = await resolve_choice_lists(used.attributes_schema, choice_lists)
    inherited = await resolve_choice_lists(used.effective_schema, choice_lists)
    if own is used.attributes_schema and inherited is used.effective_schema:
        return used
    return replace(used, attributes_schema=own, effective_schema=inherited)
