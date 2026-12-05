"""The rules that keep a connection type's parent to one level and its fields apart.

A connection type may be a subtype of one top-level connection type, named by slug, so
these checks need the other types and live here rather than in the domain.
"""

from typing import TYPE_CHECKING, Any

from app.modules.graph.application.parent_type import field_keys
from app.modules.graph.domain.errors import (
    EdgeTypeHasSubtypesError,
    InvalidParentTypeError,
)

if TYPE_CHECKING:
    from app.modules.graph.domain.edge_type import EdgeType
    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.content_filter import ContentFilter


def _names(names: set[str]) -> str:
    return ", ".join(sorted(names))


async def check_edge_type_parent(
    repos: GraphRepos,
    *,
    slug: str,
    schema: dict[str, Any] | None,
    parent: str,
    scope: ContentFilter,
) -> None:
    """Raise `InvalidParentTypeError` unless `slug` may be a subtype of `parent`.

    The parent must exist and be top-level, the type itself must have no subtypes,
    and its fields (`schema`) must not reuse a key the parent defines.
    """
    if parent == slug:
        raise InvalidParentTypeError("a connection type cannot be its own parent")
    found = await repos.edge_types.get_by_slug(parent, scope=scope)
    if found is None:
        raise InvalidParentTypeError(f"Parent connection type '{parent}' not found")
    if found.parent is not None:
        raise InvalidParentTypeError(
            f"'{parent}' is a subtype of '{found.parent}'; "
            + "only one level of parent connection types is supported"
        )
    if await repos.edge_types.list_subtypes(slug, scope=scope):
        raise InvalidParentTypeError(
            f"'{slug}' has subtypes, so it cannot be a subtype itself"
        )
    if clash := field_keys(schema) & field_keys(found.attributes_schema):
        raise InvalidParentTypeError(
            f"'{slug}' has fields its parent '{parent}' already has: {_names(clash)}"
        )


async def check_subtypes_keep_their_fields(
    repos: GraphRepos,
    *,
    parent: EdgeType,
    schema: dict[str, Any],
    scope: ContentFilter,
) -> None:
    """Raise `InvalidParentTypeError` if a new `schema` reuses a subtype's key."""
    keys = field_keys(schema)
    for subtype in await repos.edge_types.list_subtypes(str(parent.slug), scope=scope):
        if clash := keys & field_keys(subtype.attributes_schema):
            raise InvalidParentTypeError(
                f"Its subtype '{subtype.slug}' already has fields: {_names(clash)}"
            )


async def check_edge_type_has_no_subtypes(
    repos: GraphRepos, edge_type: EdgeType, *, scope: ContentFilter
) -> None:
    """Raise `EdgeTypeHasSubtypesError` naming the subtypes, if there are any."""
    if found := await repos.edge_types.list_subtypes(str(edge_type.slug), scope=scope):
        names = ", ".join(str(s.slug) for s in found)
        raise EdgeTypeHasSubtypesError(
            f"Connection type '{edge_type.slug}' still has subtypes: {names}"
        )
