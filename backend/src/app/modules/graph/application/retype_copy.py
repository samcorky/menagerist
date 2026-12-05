"""What a copy of an item takes with it when it is made as another type."""

import copy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from app.modules.graph.application._validate_attributes import validate_attributes
from app.modules.graph.application.choice_lists import resolve_choice_lists
from app.modules.graph.application.field_definitions import forget_fields
from app.modules.graph.application.parent_type import resolve_effective_schema
from app.modules.graph.application.schema_meta import archived_keys
from app.modules.graph.application.type_scope import owner_scope
from app.modules.graph.domain.errors import (
    InvalidAttributesError,
    NodeTypeNotFoundError,
)
from app.shared_kernel.slug import slugify

if TYPE_CHECKING:
    from app.modules.graph.domain.node import Node
    from app.modules.graph.ports.choice_list_source import ChoiceListSource
    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.content_filter import ContentFilter


@dataclass(frozen=True, kw_only=True)
class LeftBehind:
    """A value the new type has no field for, by the name its field has now."""

    key: str
    label: str


def target_type(source: Node, chosen: str | None, *, clear: bool) -> str | None:
    """The slug the copy will have: none, the one chosen, or the original's."""
    if clear:
        return None
    return slugify(chosen) if chosen else source.type


async def fields_of_type(
    repos: GraphRepos,
    slug: str | None,
    *,
    scope: ContentFilter,
    guard_item_write: bool = False,
) -> dict[str, Any] | None:
    """The fields of an existing type; none for no type.

    :raises NodeTypeNotFoundError: if there is no such type. A copy never makes one.
    """
    if slug is None:
        return None
    node_type = await repos.node_types.get_by_slug(
        slug, scope=scope, guard_item_write=guard_item_write
    )
    if node_type is None:
        raise NodeTypeNotFoundError(f"Node type {slug} not found")
    return await resolve_effective_schema(repos, node_type, scope=scope)


async def fields_it_has_now(repos: GraphRepos, source: Node) -> dict[str, Any] | None:
    """The fields of the original's type, to name its values; none if it is gone."""
    scope = owner_scope(source.owner_id)
    node_type = (
        await repos.node_types.get_by_slug(source.type, scope=scope)
        if source.type
        else None
    )
    if node_type is None:
        return None
    return await resolve_effective_schema(repos, node_type, scope=scope)


def _properties(schema: dict[str, Any] | None) -> dict[str, Any]:
    found = (schema or {}).get("properties")
    return found if isinstance(found, dict) else {}


def _fits(prop: dict[str, Any], key: str, value: object) -> bool:
    try:
        validate_attributes({"type": "object", "properties": {key: prop}}, {key: value})
    except InvalidAttributesError:
        return False
    return True


async def split_values(
    source: Node,
    old_schema: dict[str, Any] | None,
    new_schema: dict[str, Any] | None,
    *,
    choice_lists: ChoiceListSource | None,
) -> tuple[dict[str, Any], tuple[LeftBehind, ...]]:
    """The values the new type has a field for, and those it has not.

    A value carries over when the new type has a field under the same key, not
    archived, that the value is valid for. Empty values are neither.
    """
    resolved = await resolve_choice_lists(new_schema, choice_lists)
    wanted = _properties(resolved)
    archived = archived_keys(resolved or {})
    named = {**_properties(old_schema), **_properties(source.extra_schema)}
    carried: dict[str, Any] = {}
    left: list[LeftBehind] = []
    for key, value in source.attributes.items():
        if value is None or value == "" or value == []:
            continue
        if key in wanted and key not in archived and _fits(wanted[key], key, value):
            carried[key] = copy.deepcopy(value)
        else:
            label = str(named.get(key, {}).get("title") or key)
            left.append(LeftBehind(key=key, label=label))
    return carried, tuple(left)


def own_fields_beside(
    extra_schema: dict[str, Any] | None, new_schema: dict[str, Any] | None
) -> dict[str, Any] | None:
    """The item's own fields, less those the new type already defines."""
    if extra_schema is None:
        return None
    kept = copy.deepcopy(extra_schema)
    clashes = set(_properties(kept)) & set(_properties(new_schema))
    if not clashes:
        return kept
    for key in clashes:
        del kept["properties"][key]
    forget_fields(kept, clashes)
    return kept if kept["properties"] else None
