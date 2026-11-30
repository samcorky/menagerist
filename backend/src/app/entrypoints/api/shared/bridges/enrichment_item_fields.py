"""The enrichment module's view of an item's values, read through the graph."""

from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot
from app.modules.graph.adapters.api.dependencies import get_graph_repos
from app.modules.graph.application.field_definitions import field_kind
from app.modules.graph.application.parent_type import with_inherited
from app.modules.graph.application.schema_meta import archived_keys
from app.modules.graph.ports.unit_of_work import GraphRepos  # noqa: TC001

if TYPE_CHECKING:
    import uuid

    from app.shared_kernel.content_filter import ContentFilter

_CORE = {
    "name": FieldInfo(kind=TargetKind.TEXT, label="Name"),
    "description": FieldInfo(kind=TargetKind.LONGTEXT, label="Description"),
    "tags": FieldInfo(kind=TargetKind.TAGS, label="Tags"),
}
_KINDS = {kind.value: kind for kind in TargetKind}


class GraphItemFields:
    """Reads an item and the fields of its type through the graph repositories."""

    def __init__(self, repos: GraphRepos) -> None:
        self._repos = repos

    async def get(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> ItemSnapshot | None:
        """Return the item with the fields a converted value can be written to."""
        node = await self._repos.nodes.get(item_id, scope=scope)
        if node is None:
            return None
        fields = dict(_CORE)
        node_type = (
            None
            if node.type is None
            else await self._repos.node_types.get_by_slug(node.type, scope=scope)
        )
        if node_type is not None:
            typed = await with_inherited(self._repos, node_type, scope=scope)
            schema = typed.effective_schema or typed.attributes_schema or {}
            properties = schema.get("properties")
            if isinstance(properties, dict):
                archived = archived_keys(schema)
                for key, prop in properties.items():
                    kind = _KINDS.get(field_kind(prop) or "")
                    if kind is not None and key not in archived and key not in fields:
                        fields[key] = FieldInfo(
                            kind=kind, label=str(prop.get("title") or key)
                        )
        return ItemSnapshot(
            name=node.name,
            description=node.description,
            tags=list(node.tags),
            attributes=dict(node.attributes),
            version=node.updated_at,
            fields=fields,
        )


def get_enrichment_item_fields(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
) -> GraphItemFields:
    """Provide the item reader for a request."""
    return GraphItemFields(repos)
