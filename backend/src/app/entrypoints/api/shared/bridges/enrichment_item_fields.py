"""The enrichment module's view of an item's values, read through the graph."""

import copy
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.choice_list_source import (
    PresetChoiceListSource,
    get_choice_list_source,
)
from app.modules.enrichment.domain.conversion import (
    CHOICE_KINDS,
    OFFERING_KINDS,
    TargetKind,
)
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot
from app.modules.graph.adapters.api.dependencies import (
    get_graph_repos,
    get_update_node_type_use_case,
    get_update_node_use_case,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_graph_repos,
    create_graph_uow,
)
from app.modules.graph.application.choice_lists import (
    LIST_KEY,
    NAMESPACE,
    resolve_choice_lists,
)
from app.modules.graph.application.field_definitions import field_kind
from app.modules.graph.application.parent_type import with_inherited
from app.modules.graph.application.schema_meta import archived_keys
from app.modules.graph.application.type_scope import owner_scope
from app.modules.graph.application.update_node import UpdateNode, UpdateNodeCommand
from app.modules.graph.application.update_node_type import (
    UpdateNodeType,
    UpdateNodeTypeCommand,
)
from app.modules.graph.domain.history import ChangeCause
from app.modules.graph.ports.choice_list_source import ChoiceListSource  # noqa: TC001
from app.modules.graph.ports.unit_of_work import GraphRepos  # noqa: TC001
from app.shared_kernel.access_guard import AccessGuard  # noqa: TC001
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ForbiddenError, StaleVersionError
from app.shared_kernel.field_shapes import property_for

if TYPE_CHECKING:
    import uuid
    from collections.abc import Mapping
    from datetime import datetime

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.enrichment.domain.new_choices import NewChoice
    from app.modules.enrichment.domain.review import ItemChanges
    from app.modules.graph.domain.node import Node
    from app.shared_kernel.actor import Actor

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
        options = _offered(kind, prop)
        if kind in OFFERING_KINDS and not options:
            continue
        label = str(prop.get("title") or key)
        meta = prop.get(NAMESPACE)
        listed = isinstance(meta, dict) and LIST_KEY in meta
        fields[key] = FieldInfo(
            kind=kind,
            label=label,
            own=own,
            options=options,
            addable=kind in CHOICE_KINDS and not listed,
        )
    return set(properties)


def _options(prop: Mapping[str, Any]) -> tuple[str, ...]:
    """What a choice field offers: its own `enum`, or that of each of its entries."""
    items = prop.get("items")
    found = (items if isinstance(items, dict) else prop).get("enum")
    if not isinstance(found, list):
        return ()
    return tuple(option for option in found if isinstance(option, str))


def _offered(kind: TargetKind, prop: Mapping[str, Any]) -> tuple[str, ...]:
    """What `convert` needs to know about the field: its choices or its columns."""
    if kind is TargetKind.GROUP:
        return _columns(prop)
    return _options(prop) if kind in CHOICE_KINDS else ()


def _columns(prop: Mapping[str, Any]) -> tuple[str, ...]:
    """A group's text and number columns, each as `key:type`."""
    items = prop.get("items")
    columns = items.get("properties") if isinstance(items, dict) else None
    if not isinstance(columns, dict):
        return ()
    return tuple(
        f"{key}:{column['type']}"
        for key, column in columns.items()
        if isinstance(column, dict) and column.get("type") in ("string", "number")
    )


def _widened(schema: Mapping[str, Any], added: list[NewChoice]) -> dict[str, Any]:
    """A copy of `schema` with each choice added to its field's."""
    result = copy.deepcopy(dict(schema))
    for choice in added:
        prop = result["properties"][choice.target]
        items = prop.get("items")
        holder = items if isinstance(items, dict) else prop
        holder["enum"] = [*holder.get("enum", []), choice.value]
    return result


def _own_schema(changes: ItemChanges, node: Node) -> dict[str, Any] | None:
    """The item's own fields' definitions to write, or `None` to leave them."""
    own = (node.extra_schema or {}).get("properties") or {}
    choices = [c for c in changes.new_choices if c.target in own]
    if changes.own_schema is None and not choices:
        return None
    schema = dict(changes.own_schema or node.extra_schema or {})
    properties = dict(schema.get("properties") or {})
    for added in changes.new_fields:
        properties[added.key] = property_for(added.kind.value, added.label)
    return _widened({**schema, "properties": properties}, choices)


class GraphItemFields:
    """Reads an item and the fields of its type through the graph repositories."""

    def __init__(
        self,
        repos: GraphRepos,
        update_node: UpdateNode,
        choice_lists: ChoiceListSource | None = None,
        update_type: UpdateNodeType | None = None,
        guard: AccessGuard | None = None,
    ) -> None:
        self._repos = repos
        self._update_node = update_node
        self._choice_lists = choice_lists
        self._update_type = update_type
        self._guard = guard

    async def may_add_type_choices(self, actor: Actor) -> bool:
        """Whether `actor` may change item types, which a new choice does."""
        if self._update_type is None or self._guard is None:
            return False
        try:
            await self._guard.check(actor, UpdateNodeType.access)
        except ForbiddenError:
            return False
        return True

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
        run_id: uuid.UUID | None = None,
        group_id: uuid.UUID | None = None,
    ) -> ItemSnapshot:
        """Write `changes` through the item update, which checks the version.

        The update validates the values against the item's type and the actor's
        permission to change the item, so enrichment adds no rule of its own here.
        """
        node = await self._repos.nodes.get(item_id, scope=ContentFilter.of(actor.id))
        if node is not None and changes.new_choices:
            # Checked before the type is touched; the update below checks it again.
            if node.updated_at != expected_version:
                raise StaleVersionError("This item has changed since you read it.")
            await self._add_type_choices(node, changes, actor)
        own_schema = None if node is None else _own_schema(changes, node)
        node = await self._update_node.handle(
            UpdateNodeCommand(
                node_id=item_id,
                name=changes.name,
                description=changes.description,
                tags=changes.tags,
                attributes=changes.attributes,
                extra_schema=own_schema,
                expected_version=expected_version,
                cause=ChangeCause.ENRICHMENT,
                run_id=run_id,
                group_id=group_id,
            ),
            actor,
        )
        return await self._snapshot(node, owner_scope(node.owner_id))

    async def _add_type_choices(
        self, node: Node, changes: ItemChanges, actor: Actor
    ) -> None:
        """Add the choices of the type's fields to whichever type defines each."""
        own = (node.extra_schema or {}).get("properties") or {}
        wanted = [c for c in changes.new_choices if c.target not in own]
        if not wanted or node.type is None or self._update_type is None:
            return
        scope = owner_scope(node.owner_id)
        node_type = await self._repos.node_types.get_by_slug(node.type, scope=scope)
        while node_type is not None and wanted:
            schema = node_type.attributes_schema or {}
            defined = schema.get("properties") or {}
            here = [c for c in wanted if c.target in defined]
            wanted = [c for c in wanted if c.target not in defined]
            if here:
                await self._update_type.handle(
                    UpdateNodeTypeCommand(
                        node_type_id=node_type.id,
                        attributes_schema=_widened(schema, here),
                        cause=ChangeCause.ENRICHMENT,
                    ),
                    actor,
                )
            node_type = (
                await self._repos.node_types.get_by_slug(node_type.parent, scope=scope)
                if node_type.parent
                else None
            )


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


class SessionItemFields(SessionItemValues):
    """`GraphItemFields` over a session of its own for each call, for the worker.

    It cannot add choices to a type: that is a person's decision, made in a review.
    """

    async def may_add_type_choices(self, actor: Actor) -> bool:
        """A worker never changes an item type."""
        return False

    async def write(
        self,
        item_id: uuid.UUID,
        changes: ItemChanges,
        *,
        expected_version: datetime,
        actor: Actor,
        run_id: uuid.UUID | None = None,
        group_id: uuid.UUID | None = None,
    ) -> ItemSnapshot:
        """Write `changes` as `GraphItemFields` does."""
        async with self._factory() as session:
            update = UpdateNode(create_graph_uow(self._factory), get_access_guard())
            return await GraphItemFields(build_graph_repos(session), update).write(
                item_id,
                changes,
                expected_version=expected_version,
                actor=actor,
                run_id=run_id,
                group_id=group_id,
            )


def get_enrichment_item_fields(
    repos: Annotated[GraphRepos, Depends(get_graph_repos)],
    update_node: Annotated[UpdateNode, Depends(get_update_node_use_case)],
    choice_lists: Annotated[PresetChoiceListSource, Depends(get_choice_list_source)],
    update_type: Annotated[UpdateNodeType, Depends(get_update_node_type_use_case)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GraphItemFields:
    """Provide the item reader and writer for a request."""
    return GraphItemFields(repos, update_node, choice_lists, update_type, guard)
