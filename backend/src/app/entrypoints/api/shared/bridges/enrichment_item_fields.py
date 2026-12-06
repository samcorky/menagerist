"""The enrichment module's view of an item's values, read through the graph."""

from typing import TYPE_CHECKING, Annotated, Any

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.choice_list_source import (
    PresetChoiceListSource,
    get_choice_list_source,
)
from app.modules.enrichment.domain.conversion import CHOICE_KINDS, TargetKind
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot
from app.modules.graph.adapters.api.dependencies import (
    get_graph_repos,
    get_update_node_use_case,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_graph_repos,
    create_graph_uow,
)
from app.modules.graph.application.choice_lists import resolve_choice_lists
from app.modules.graph.application.field_definitions import field_kind
from app.modules.graph.application.parent_type import with_inherited
from app.modules.graph.application.schema_meta import archived_keys
from app.modules.graph.application.type_scope import owner_scope
from app.modules.graph.application.update_node import UpdateNode, UpdateNodeCommand
from app.modules.graph.domain.history import ChangeCause
from app.modules.graph.ports.choice_list_source import ChoiceListSource  # noqa: TC001
from app.modules.graph.ports.unit_of_work import GraphRepos  # noqa: TC001
from app.shared_kernel.field_shapes import property_for

if TYPE_CHECKING:
    import uuid
    from collections.abc import Mapping
    from datetime import datetime

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.enrichment.domain.review import ItemChanges
    from app.modules.graph.domain.node import Node
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.content_filter import ContentFilter

_CORE = {
    "name": FieldInfo(kind=TargetKind.TEXT, label="Name"),
    "description": FieldInfo(kind=TargetKind.LONGTEXT, label="Description"),
    "tags": FieldInfo(kind=TargetKind.TAGS, label="Tags"),
}
_KINDS = {kind.value: kind for kind in TargetKind}


def _add_fields(
    fields: dict[str, FieldInfo],
    schema: Mapping[str, Any] | None,
    *,
    own: bool = False,
) -> set[str]:
    """Add the fields of `schema` enrichment can write, keeping any already there.

    Returns every key `schema` defines.
    """
    schema = dict(schema or {})
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return set()
    archived = archived_keys(schema)
    for key, prop in properties.items():
        kind = _KINDS.get(field_kind(prop) or "")
        if kind is None or key in archived or key in fields:
            continue
        options = _options(prop) if kind in CHOICE_KINDS else ()
        if kind in CHOICE_KINDS and not options:
            continue
        label = str(prop.get("title") or key)
        fields[key] = FieldInfo(kind=kind, label=label, own=own, options=options)
    return set(properties)


def _options(prop: Mapping[str, Any]) -> tuple[str, ...]:
    """What a choice field offers: its own `enum`, or that of each of its entries."""
    items = prop.get("items")
    found = (items if isinstance(items, dict) else prop).get("enum")
    if not isinstance(found, list):
        return ()
    return tuple(option for option in found if isinstance(option, str))


def _own_schema(changes: ItemChanges) -> dict[str, Any] | None:
    """The item's own fields' definitions to write, or `None` to leave them."""
    if changes.own_schema is None:
        return None
    properties = dict(changes.own_schema.get("properties") or {})
    for added in changes.new_fields:
        properties[added.key] = property_for(added.kind.value, added.label)
    return {**changes.own_schema, "properties": properties}


class GraphItemFields:
    """Reads an item and the fields of its type through the graph repositories."""

    def __init__(
        self,
        repos: GraphRepos,
        update_node: UpdateNode,
        choice_lists: ChoiceListSource | None = None,
    ) -> None:
        self._repos = repos
        self._update_node = update_node
        self._choice_lists = choice_lists

    async def get(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> ItemSnapshot | None:
        """Return the item with the fields a converted value can be written to."""
        node = await self._repos.nodes.get(item_id, scope=scope)
        return None if node is None else await self._snapshot(node, scope)

    async def _snapshot(self, node: Node, scope: ContentFilter) -> ItemSnapshot:
        fields = dict(_CORE)
        reserved: set[str] = set()
        node_type = (
            None
            if node.type is None
            else await self._repos.node_types.get_by_slug(node.type, scope=scope)
        )
        if node_type is not None:
            typed = await with_inherited(self._repos, node_type, scope=scope)
            schema = typed.effective_schema or typed.attributes_schema
            resolved = await resolve_choice_lists(schema, self._choice_lists)
            reserved |= _add_fields(fields, resolved)
        own = await resolve_choice_lists(node.extra_schema, self._choice_lists)
        reserved |= _add_fields(fields, own, own=True)
        return ItemSnapshot(
            name=node.name,
            description=node.description,
            tags=list(node.tags),
            attributes=dict(node.attributes),
            version=node.updated_at,
            fields=fields,
            reserved=frozenset(reserved - set(fields)),
            own_schema=node.extra_schema,
        )

    async def write(
        self,
        item_id: uuid.UUID,
        changes: ItemChanges,
        *,
        expected_version: datetime,
        actor: Actor,
    ) -> ItemSnapshot:
        """Write `changes` through the item update, which checks the version.

        The update validates the values against the item's type and the actor's
        permission to change the item, so enrichment adds no rule of its own here.
        """
        node = await self._update_node.handle(
            UpdateNodeCommand(
                node_id=item_id,
                name=changes.name,
                description=changes.description,
                tags=changes.tags,
                attributes=changes.attributes,
                extra_schema=_own_schema(changes),
                expected_version=expected_version,
                cause=ChangeCause.ENRICHMENT,
            ),
            actor,
        )
        return await self._snapshot(node, owner_scope(node.owner_id))


class SessionItemValues:
    """An item's values over a session of its own for each read, for the worker."""

    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def get(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> ItemSnapshot | None:
        """Return the item, or `None` if it cannot be seen."""
        async with self._factory() as session:
            update = UpdateNode(create_graph_uow(self._factory), get_access_guard())
            fields = GraphItemFields(build_graph_repos(session), update)
            return await fields.get(item_id, scope=scope)


def get_enrichment_item_fields(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    update_node: Annotated[UpdateNode, Depends(get_update_node_use_case)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
) -> GraphItemFields:
    """Provide the item reader and writer for a request."""
    return GraphItemFields(repos, update_node, choice_lists)
