"""Resolve "in collection" conditions: what each collection is, and its limits.

A manual collection is matched by its membership rows; with no ids, every manual
collection of the caller's is one target and none is looked up, so the cost does not
grow with how many there are (#757). A smart collection is
inlined as its stored filter, up to `MAX_NESTING` levels, never twice on one
path and at most `MAX_EXPANSIONS` times per query. Anything else (gone, not the
caller's, cyclic, too deep, past the limit) becomes a stale target and matches
nothing. Each gets a warning, except those past the limit, which share one.
A smart collection that reaches the one being saved is refused.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Final

from app.modules.graph.application.field_scope_expansion import expand_field_scopes
from app.modules.graph.application.query_resolution import resolve_fields
from app.modules.graph.application.type_families import Families, expand_type_families
from app.modules.graph.domain.expression import ComputedFields
from app.modules.graph.domain.query import (
    CollectionCondition,
    CollectionTarget,
    ConnectionCondition,
    EveryManualTarget,
    FieldCondition,
    FieldKey,
    Group,
    InvalidQueryError,
    ManualTarget,
    Query,
    QueryWarning,
    SmartTarget,
    StaleTarget,
    parse_query,
)
from app.modules.graph.ports.collection_definitions import CollectionDefinitions
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from app.modules.graph.domain.query import Condition

MAX_NESTING: Final = 3
MAX_EXPANSIONS: Final = 50
GONE: Final = "That collection no longer exists."

type _Trail = tuple[uuid.UUID, ...]


@dataclass(kw_only=True)
class Expansion:
    """The query filter with collection targets filled in.

    `kinds`, `computed` and `stale` cover the fields of inlined smart collections,
    to be merged with the query's own.
    """

    where: Group | None
    kinds: dict[FieldKey, str] = field(default_factory=dict)
    computed: dict[str, ComputedFields] = field(default_factory=dict)
    stale: set[FieldCondition] = field(default_factory=set)
    warnings: list[QueryWarning] = field(default_factory=list)


@dataclass
class _Expander:
    definitions: CollectionDefinitions | None
    scope: ContentFilter
    schemas: Mapping[str, Mapping[str, Any]]
    families: Families
    self_id: uuid.UUID | None
    out: Expansion
    expansions: int = 0
    # Where each smart collection past `MAX_EXPANSIONS` was found, reported once.
    omitted: list[str] = field(default_factory=list)

    async def group(self, group: Group, path: str, trail: _Trail) -> Group:
        children: list[Group | Condition] = []
        for index, child in enumerate(group.children):
            child_path = f"{path}.children[{index}]"
            if isinstance(child, Group):
                children.append(await self.group(child, child_path, trail))
            elif isinstance(child, CollectionCondition):
                if child.ids:
                    targets = [
                        await self.target(cid, f"{child_path}.in[{n}]", trail)
                        for n, cid in enumerate(child.ids)
                    ]
                else:
                    targets = await self.every(child_path, trail)
                children.append(replace(child, targets=tuple(targets)))
            elif isinstance(child, ConnectionCondition) and child.where is not None:
                inner = await self.group(child.where, f"{child_path}.where", trail)
                children.append(replace(child, where=inner))
            else:
                children.append(child)
        return replace(group, children=tuple(children))

    async def every(self, path: str, trail: _Trail) -> list[CollectionTarget]:
        """What every collection means: the manual ones as one target, smart inlined.

        The collections this search is part of are left out: it cannot be a member
        of itself. Nothing is looked up per manual collection, so the cost does not
        grow with how many there are.
        """
        if self.definitions is None:
            return []
        if len(trail) >= MAX_NESTING:
            self.out.warnings.append(
                QueryWarning(path, "Collections are nested too deeply.")
            )
            return []
        targets: list[CollectionTarget] = [EveryManualTarget()]
        smart = [
            found
            for found in await self.definitions.list_smart(self.scope)
            if found.id != self.self_id and found.id not in trail
        ]
        targets.extend(
            [
                await self.inline(found.id, found.definition, f"{path}.in[{n}]", trail)
                for n, found in enumerate(smart)
            ]
        )
        return targets

    def stale(self, collection_id: uuid.UUID, path: str, why: str) -> CollectionTarget:
        self.out.warnings.append(QueryWarning(path, why))
        return StaleTarget(id=collection_id)

    async def target(
        self, collection_id: uuid.UUID, path: str, trail: _Trail
    ) -> CollectionTarget:
        if collection_id == self.self_id:
            names = " > ".join(str(c) for c in (*trail, collection_id))
            msg = f"A smart collection cannot refer to itself ({names})."
            raise InvalidQueryError(msg, path=path)
        if collection_id in trail:
            return self.stale(
                collection_id, path, "That collection refers back to itself."
            )
        if len(trail) >= MAX_NESTING:
            return self.stale(collection_id, path, "Collections are nested too deeply.")
        found = (
            None
            if self.definitions is None
            else await self.definitions.get(collection_id, self.scope)
        )
        if found is None:
            return self.stale(collection_id, path, GONE)
        if found.definition is None:
            return ManualTarget(id=collection_id)
        return await self.inline(collection_id, found.definition, path, trail)

    async def inline(
        self,
        collection_id: uuid.UUID,
        definition: Mapping[str, Any],
        path: str,
        trail: _Trail,
    ) -> CollectionTarget:
        """A smart collection as its stored filter, up to `MAX_EXPANSIONS` per query."""
        if self.expansions >= MAX_EXPANSIONS:
            self.omitted.append(path)
            return StaleTarget(id=collection_id)
        self.expansions += 1
        return await self.smart(collection_id, definition, path, trail)

    async def smart(
        self,
        collection_id: uuid.UUID,
        definition: Mapping[str, Any],
        path: str,
        trail: _Trail,
    ) -> CollectionTarget:
        try:
            parsed = parse_query(definition)
            parsed = replace(
                parsed,
                where=expand_field_scopes(
                    expand_type_families(parsed.where, self.families), self.schemas
                ),
            )
            resolution = resolve_fields(Query(where=parsed.where), self.schemas)
        except InvalidQueryError:
            return self.stale(
                collection_id, path, "That collection's search is no longer valid."
            )
        self.out.kinds.update(resolution.kinds)
        self.out.computed.update(resolution.computed)
        self.out.stale.update(resolution.stale)
        self.out.warnings.extend(
            QueryWarning(path + w.path.removeprefix("where"), w.message)
            for w in resolution.warnings
        )
        where = None
        if parsed.where is not None:
            where = await self.group(parsed.where, path, (*trail, collection_id))
        return SmartTarget(id=collection_id, where=where)


async def expand_collections(
    where: Group | None,
    *,
    definitions: CollectionDefinitions | None,
    scope: ContentFilter,
    schemas: Mapping[str, Mapping[str, Any]],
    families: Families,
    self_id: uuid.UUID | None,
) -> Expansion:
    """Fill in the targets of every collection condition under `where`.

    Raises:
        InvalidQueryError: If a smart collection reaches `self_id`.
    """
    out = Expansion(where=None)
    if where is not None:
        expander = _Expander(definitions, scope, schemas, families, self_id, out)
        out.where = await expander.group(where, "where", ())
        if expander.omitted:
            count = len(expander.omitted)
            noun = "smart collection was" if count == 1 else "smart collections were"
            message = (
                f"{count} {noun} left out: a search uses at most {MAX_EXPANSIONS}."
            )
            out.warnings.append(QueryWarning(expander.omitted[0], message))
    return out
