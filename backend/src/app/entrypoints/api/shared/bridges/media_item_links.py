"""The media module's view of an item's link fields, read through the graph."""

import re
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import Depends

from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos
from app.modules.graph.application.field_definitions import field_kind
from app.modules.graph.application.parent_type import with_inherited
from app.modules.media.ports.item_links import ItemLink
from app.platform.database import get_session_factory

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncIterator, Mapping

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.content_filter import ContentFilter

_WEB_ADDRESS = re.compile(r"https?://\S+", re.IGNORECASE)


class GraphItemLinks:
    """Reads a link field's address from an item and its type's fields."""

    def __init__(self, repos: GraphRepos) -> None:
        self._repos = repos

    async def link(
        self, item_id: uuid.UUID, field: str, *, scope: ContentFilter
    ) -> ItemLink | None:
        """The address in `field`, if it is one of the item's link fields."""
        node = await self._repos.nodes.get(item_id, scope=scope)
        if node is None:
            return None
        prop = _property(node.extra_schema, field)
        if prop is None and node.type is not None:
            node_type = await self._repos.node_types.get_by_slug(node.type, scope=scope)
            if node_type is not None:
                typed = await with_inherited(self._repos, node_type, scope=scope)
                schema = typed.effective_schema or typed.attributes_schema
                prop = _property(schema, field)
        value = node.attributes.get(field)
        if (
            prop is None
            or not _is_link(prop)
            or not isinstance(value, str)
            or not _WEB_ADDRESS.fullmatch(value.strip())
        ):
            return None
        label = prop.get("title") if isinstance(prop.get("title"), str) else field
        return ItemLink(url=value.strip(), name=f"{node.name} {label}")


def _is_link(prop: Mapping[str, Any]) -> bool:
    """A link field: of the url kind, or a string in the `uri` format."""
    return field_kind(dict(prop)) == "url" or (
        prop.get("type") == "string" and prop.get("format") == "uri"
    )


def _property(schema: Mapping[str, Any] | None, field: str) -> dict[str, Any] | None:
    properties = (schema or {}).get("properties")
    prop = properties.get(field) if isinstance(properties, dict) else None
    return prop if isinstance(prop, dict) else None


async def get_media_item_links(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> AsyncIterator[GraphItemLinks]:
    """Yield the link reader, backed by a read session on the graph tables."""
    async with session_factory() as session:
        yield GraphItemLinks(build_graph_repos(session))
