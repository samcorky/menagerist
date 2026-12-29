"""Parse a stored query and resolve it against the current item types."""

from dataclasses import replace
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any

from app.modules.graph.application.collection_expansion import expand_collections
from app.modules.graph.application.edge_type_parent import as_applied
from app.modules.graph.application.field_scope_expansion import expand_field_scopes
from app.modules.graph.application.query_resolution import (
    ConnectionResolution,
    connection_references,
    resolve_connection_sorts,
    resolve_connections,
    resolve_details,
    resolve_fields,
)
from app.modules.graph.application.schema_meta import search_excluded_keys
from app.modules.graph.application.type_catalogue import (
    load_edge_types,
    load_node_types,
)
from app.modules.graph.application.type_families import (
    expand_type_families,
    relationship_infos,
    type_views,
)
from app.modules.graph.domain.expression import Related, related_steps, where_json
from app.modules.graph.domain.location import AreaRef
from app.modules.graph.domain.query import (
    QUERY_VERSION,
    CollectionCondition,
    ConnectionCondition,
    EveryManualTarget,
    FieldCondition,
    FieldResolution,
    Group,
    InvalidQueryError,
    ManualTarget,
    MediaCondition,
    Query,
    QueryWarning,
    RelationshipInfo,
    ResolvedQuery,
    SortKey,
    SourceLinkCondition,
    SourcePictureCondition,
    TextCondition,
    TypeCondition,
    parse_query,
    walk_conditions,
)
from app.modules.graph.ports.external_conditions import TypeSourcing

if TYPE_CHECKING:
    import uuid
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

    from app.modules.graph.domain.expression import ComputedFields
    from app.modules.graph.domain.node_type import NodeType
    from app.modules.graph.domain.query import Condition
    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.outline import Outline


def utc_today() -> date:
    """Return today's date in UTC."""
    return datetime.now(UTC).date()


async def _resolve_connections(
    repos: GraphRepos, where: Group | None, scope: ContentFilter
) -> ConnectionResolution:
    """Resolve connection conditions with one read per kind of lookup."""
    named = connection_references(where)
    live: dict[str, RelationshipInfo] = {}
    if named.slugs:
        found_types = relationship_infos(await load_edge_types(repos, scope))
        live = {s: info for s, info in found_types.items() if s in named.slugs}
    visible: set[uuid.UUID] = set()
    if named.items:
        found = await repos.nodes.list(
            scope=scope, after=None, limit=len(named.items), ids=named.items
        )
        visible = {node.id for node in found}
    return resolve_connections(where, live=live, visible=visible)


async def related_relationships(
    repos: GraphRepos, computed: Iterable[ComputedFields], scope: ContentFilter
) -> dict[str, RelationshipInfo]:
    """The live connection types the computed fields count, read only when one does."""
    slugs = {
        step.relationship
        for fields in computed
        for expression in fields.expressions.values()
        for step in related_steps(expression)
    }
    if not slugs:
        return {}
    found = relationship_infos(await load_edge_types(repos, scope))
    return {slug: info for slug, info in found.items() if slug in slugs}


async def related_wheres(
    repos: GraphRepos,
    computed: Iterable[ComputedFields],
    today: date,
    scope: ContentFilter,
) -> dict[Related, ResolvedQuery]:
    """What the filter of each related step that has one resolves to.

    A filter is resolved as a search of its own, on the far items. One that no longer
    parses is left out, so its step reads as missing. A filter holds no computed field
    that counts with a filter, so one is never resolved inside another.
    """
    found: dict[Related, ResolvedQuery] = {}
    for fields in computed:
        for expression in fields.expressions.values():
            for step in related_steps(expression):
                if step.where is None or step in found:
                    continue
                try:
                    found[step], _ = await prepare_query(
                        repos,
                        {"v": QUERY_VERSION, "where": where_json(step)},
                        today,
                        scope=scope,
                        nested=True,
                    )
                except InvalidQueryError:
                    continue
    return found


async def _relationship_schemas(
    repos: GraphRepos,
    where: Group | None,
    relationships: Mapping[str, RelationshipInfo],
    scope: ContentFilter,
) -> dict[str, dict[str, Any]]:
    """The schema of each relationship type filtered on, its parent's fields included.

    Read only when a condition is about a connection's own fields.
    """
    wanted = {
        condition.relationship
        for _, condition in walk_conditions(where)
        if isinstance(condition, ConnectionCondition)
        and condition.details is not None
        and condition.relationship in relationships
    }
    if not wanted:
        return {}
    return {
        str(found.slug): (await as_applied(repos, found, scope=scope)).attributes_schema
        or {}
        for found in await load_edge_types(repos, scope)
        if str(found.slug) in wanted
    }


async def _sort_connections(
    repos: GraphRepos, sort: Sequence[SortKey], scope: ContentFilter
) -> tuple[FieldResolution, dict[str, RelationshipInfo]]:
    """Resolve a sort by connections: the live types it names, and their fields' kinds.

    Connection types are read only when the sort names one.
    """
    named = {
        slug
        for key in sort
        if (
            slug := key.type
            if key.by == "connection_field"
            else key.relationship
            if key.by == "linked_field"
            else None
        )
    }
    if not named:
        return FieldResolution(kinds={}, warnings=[]), {}
    edge_types = await load_edge_types(repos, scope)
    live = {
        slug: info
        for slug, info in relationship_infos(edge_types).items()
        if slug in named
    }
    schemas = {
        str(found.slug): (await as_applied(repos, found, scope=scope)).attributes_schema
        or {}
        for found in edge_types
        if str(found.slug) in named
    }
    return resolve_connection_sorts(sort, schemas, live), live


async def _required_sources(
    repos: GraphRepos,
    where: Group | None,
    node_types: Sequence[NodeType],
    scope: ContentFilter,
    enabled: frozenset[str] | None,
) -> Mapping[str, frozenset[str]]:
    """What "every source" means for each type, when a condition asks.

    A source that is off cannot be linked to, so it is not asked for.
    """
    if repos.external is None or not any(
        isinstance(condition, SourceLinkCondition) and condition.every
        for _, condition in walk_conditions(where)
    ):
        return {}
    ids = {str(t.slug): t.id for t in node_types}
    used = await repos.external.sources_of_types(
        [
            TypeSourcing(
                slug=str(t.slug),
                id=t.id,
                parent_id=ids.get(str(t.parent)) if t.parent else None,
            )
            for t in node_types
        ],
        scope,
    )
    return {
        slug: wanted
        for slug, keys in used.items()
        if (wanted := keys if enabled is None else keys & enabled)
    }


def _with_details(where: Group | None) -> Iterator[tuple[str, Condition]]:
    """Every condition, those on connections' own fields included."""
    for path, condition in walk_conditions(where):
        yield path, condition
        if isinstance(condition, ConnectionCondition):
            yield from walk_conditions(condition.details, f"{path}.details")


async def _resolve_areas(
    repos: GraphRepos, where: Group | None, scope: ContentFilter
) -> tuple[dict[uuid.UUID, Outline], set[FieldCondition], list[QueryWarning]]:
    """Read the saved areas conditions name; a condition naming none is stale."""
    areas: dict[uuid.UUID, Outline] = {}
    stale: set[FieldCondition] = set()
    warnings: list[QueryWarning] = []
    for path, condition in _with_details(where):
        if not isinstance(condition, FieldCondition):
            continue
        wanted = condition.value
        if not isinstance(wanted, AreaRef) or wanted.area in areas:
            continue
        found = (
            None
            if repos.areas is None
            else await repos.areas.get(wanted.area, scope=scope)
        )
        if found is None:
            stale.add(condition)
            warnings.append(QueryWarning(path, "That area no longer exists."))
        else:
            areas[wanted.area] = found.outline
    return areas, stale, warnings


async def prepare_query(
    repos: GraphRepos,
    raw: Mapping[str, Any],
    today: date,
    *,
    scope: ContentFilter,
    self_id: uuid.UUID | None = None,
    nested: bool = False,
) -> tuple[ResolvedQuery, list[QueryWarning]]:
    """Return the query ready to run, and the conditions that no longer apply.

    `scope` decides which collections the query may name. `self_id` is the smart
    collection being saved, so a reference back to it can be refused. `nested` is a
    filter of a related step: it resolves no filters of its own.

    Raises:
        InvalidQueryError: For a malformed query, an operator or value that does
            not fit a field that still exists, or a collection that refers to
            itself.
    """
    node_types = await load_node_types(repos, scope)
    schemas, families = type_views(node_types)
    parsed = parse_query(raw)
    parsed = replace(
        parsed,
        where=expand_field_scopes(
            expand_type_families(parsed.where, families), schemas
        ),
    )
    resolution = resolve_fields(parsed, schemas)
    expansion = await expand_collections(
        parsed.where,
        definitions=repos.definitions,
        scope=scope,
        schemas=schemas,
        families=families,
        self_id=self_id,
    )
    connections = await _resolve_connections(repos, expansion.where, scope)
    details = resolve_details(
        expansion.where,
        await _relationship_schemas(
            repos, expansion.where, connections.relationships, scope
        ),
        connections.relationships,
    )
    sorted_by, sort_relationships = await _sort_connections(repos, parsed.sort, scope)
    areas, lost, area_warnings = await _resolve_areas(repos, expansion.where, scope)
    warnings = [
        *resolution.warnings,
        *expansion.warnings,
        *connections.warnings,
        *details.warnings,
        *sorted_by.warnings,
        *area_warnings,
    ]
    if repos.external is None:
        warnings.extend(
            QueryWarning(path, "That cannot be checked here.")
            for path, condition in walk_conditions(expansion.where)
            if isinstance(
                condition,
                MediaCondition | SourcePictureCondition | SourceLinkCondition,
            )
            or (
                isinstance(condition, CollectionCondition)
                and any(
                    isinstance(t, ManualTarget | EveryManualTarget)
                    for t in condition.targets
                )
            )
        )
    # Which sources are on is asked once, and only for a query that is about a source's
    # picture, so every other search pays nothing for it.
    source_providers = (
        await repos.external.enabled_sources()
        if repos.external is not None
        and any(
            isinstance(condition, SourcePictureCondition)
            or (isinstance(condition, SourceLinkCondition) and condition.every)
            for _, condition in walk_conditions(expansion.where)
        )
        else None
    )
    required_sources = await _required_sources(
        repos, expansion.where, node_types, scope, source_providers
    )
    computed = {**resolution.computed, **expansion.computed}
    related = await related_relationships(repos, computed.values(), scope)
    resolved = ResolvedQuery(
        query=Query(where=expansion.where, sort=parsed.sort),
        field_kinds={**resolution.kinds, **expansion.kinds},
        search_exclusions={
            slug: keys
            for slug, schema in schemas.items()
            if (keys := search_excluded_keys(schema))
        },
        today=today,
        stale=resolution.stale | expansion.stale | lost,
        computed=computed,
        scope=scope,
        detail_kinds={**details.kinds, **sorted_by.kinds},
        stale_details=details.stale | lost,
        relationships={**related, **connections.relationships},
        sort_relationships=sort_relationships,
        visible_items=connections.visible_items,
        families=families,
        source_providers=source_providers,
        required_sources=required_sources,
        areas=areas,
        related_wheres={}
        if nested
        else await related_wheres(repos, computed.values(), today, scope),
    )
    return resolved, warnings


_EDGE_SORTS = frozenset({"created", "updated", "field", "distance"})


def _check_edge_query(where: Group | None, sort: Sequence[SortKey]) -> None:
    """Refuse what a search of connections cannot read: only their own fields."""
    for path, condition in walk_conditions(where):
        if isinstance(condition, TextCondition | TypeCondition):
            continue
        if not isinstance(condition, FieldCondition):
            raise InvalidQueryError("Not something a connection has.", path=path)
        if condition.type is None:
            raise InvalidQueryError(
                "A field of a connection names its connection type.", path=path
            )
    for index, key in enumerate(sort):
        if key.by not in _EDGE_SORTS:
            raise InvalidQueryError(
                "Connections sort by date added, date changed or a field.",
                path=f"sort[{index}]",
            )


async def prepare_edge_query(
    repos: GraphRepos, raw: Mapping[str, Any], today: date, *, scope: ContentFilter
) -> tuple[ResolvedQuery, list[QueryWarning]]:
    """Return a search of connections ready to run, and what no longer applies.

    The tree is the items' (`parse_query`): its conditions are fields of a
    connection type and its sort is by when a connection was added or changed, a
    field's value or a place's distance. The fields resolve against the
    connection types' schemas, a subtype's including its parent's.

    Raises:
        InvalidQueryError: For a malformed query, a condition about anything but a
            connection's fields, or an operator or value that does not fit a field.
    """
    parsed = parse_query(raw)
    _check_edge_query(parsed.where, parsed.sort)
    edge_types = await load_edge_types(repos, scope)
    named = {
        condition.type
        for _, condition in walk_conditions(parsed.where)
        if isinstance(condition, FieldCondition)
    } | {key.type for key in parsed.sort if key.type}
    schemas = {
        str(found.slug): (await as_applied(repos, found, scope=scope)).attributes_schema
        or {}
        for found in edge_types
        if str(found.slug) in named
    }
    resolution = resolve_fields(parsed, schemas)
    areas, lost, area_warnings = await _resolve_areas(repos, parsed.where, scope)
    resolved = ResolvedQuery(
        query=parsed,
        field_kinds={},
        search_exclusions={},
        today=today,
        detail_kinds=resolution.kinds,
        stale_details=resolution.stale | lost,
        relationships=relationship_infos(edge_types),
        areas=areas,
    )
    return resolved, [*resolution.warnings, *area_warnings]


async def count_matching(
    repos: GraphRepos,
    raw: Mapping[str, Any],
    scope: ContentFilter,
    *,
    cap: int | None,
    today: Callable[[], date] = utc_today,
) -> tuple[int, bool]:
    """Return how many items in `scope` match, up to `cap`, and whether it was capped.

    With `cap=None` the count is exact and never capped.

    Raises:
        InvalidQueryError: As `prepare_query`.
    """
    resolved, _ = await prepare_query(repos, raw, today(), scope=scope)
    if cap is None:
        return await repos.nodes.search_count(scope=scope, resolved=resolved), False
    # One past the cap tells "exactly the cap" from "more than the cap".
    counted = await repos.nodes.search_count(
        scope=scope, resolved=resolved, limit=cap + 1
    )
    return min(counted, cap), counted > cap


async def count_edges_matching(
    repos: GraphRepos,
    raw: Mapping[str, Any],
    scope: ContentFilter,
    *,
    cap: int | None,
    today: Callable[[], date] = utc_today,
) -> tuple[int, bool]:
    """Return how many connections in `scope` match, up to `cap`, and if capped.

    As `count_matching`, for the connection query language.

    Raises:
        InvalidQueryError: As `prepare_edge_query`.
    """
    resolved, _ = await prepare_edge_query(repos, raw, today(), scope=scope)
    if cap is None:
        return await repos.edges.search_count(scope=scope, resolved=resolved), False
    counted = await repos.edges.search_count(
        scope=scope, resolved=resolved, limit=cap + 1
    )
    return min(counted, cap), counted > cap


async def item_matches(
    repos: GraphRepos,
    raw: Mapping[str, Any],
    scope: ContentFilter,
    item_id: uuid.UUID,
    *,
    today: Callable[[], date] = utc_today,
) -> bool:
    """Return whether the live item `item_id` in `scope` matches the query.

    Raises:
        InvalidQueryError: As `prepare_query`.
    """
    resolved, _ = await prepare_query(repos, raw, today(), scope=scope)
    counted = await repos.nodes.search_count(
        scope=scope, resolved=resolved, limit=1, ids=[item_id]
    )
    return counted > 0
