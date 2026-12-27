import uuid
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.collections.application.permissions import CollectionPermission
from app.modules.collections.domain.collection import Collection, CollectionKind
from app.modules.collections.domain.definition_warning import DefinitionWarning
from app.modules.collections.domain.errors import (
    CollectionNotFoundError,
    InvalidDefinitionError,
)

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.collections.ports.connection_lookup import ConnectionLookup  # noqa: TC001
from app.modules.collections.ports.definition_checker import DefinitionChecker  # noqa: TC001

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.collections.ports.item_lookup import ItemLookup  # noqa: TC001
from app.modules.collections.ports.unit_of_work import CollectionsRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.content_filter import ContentFilter  # noqa: TC001
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()

# Matches the search endpoint's total cap.
ITEM_COUNT_CAP = 1000


@dataclass(kw_only=True, frozen=True)
class CollectionSummary:
    """A collection with the number of its members that are live items.

    For a smart collection the count stops at `ITEM_COUNT_CAP`, and
    `item_count_capped` says so. `item_count` is None where a list was asked not to
    count. `warnings` lists the parts of its definition
    that no longer apply; only `GetCollection` fills them.
    """

    collection: Collection
    item_count: int | None
    item_count_capped: bool = False
    warnings: tuple[DefinitionWarning, ...] = ()


async def summarise(
    repos: CollectionsRepos,
    items: ItemLookup,
    connections: ConnectionLookup,
    collection: Collection,
    scope: ContentFilter,
) -> CollectionSummary:
    """Count `collection`'s members that are live items visible in `scope`.

    A collection of connections counts the connections its search finds.
    """
    if (
        collection.kind is CollectionKind.CONNECTIONS
        and collection.definition is not None
    ):
        count, capped = await connections.count_matching(
            collection.definition, scope, cap=ITEM_COUNT_CAP
        )
        return CollectionSummary(
            collection=collection, item_count=count, item_count_capped=capped
        )
    if collection.kind is CollectionKind.DYNAMIC and collection.definition is not None:
        count, capped = await items.count_matching(
            collection.definition, scope, cap=ITEM_COUNT_CAP
        )
        return CollectionSummary(
            collection=collection, item_count=count, item_count_capped=capped
        )
    member_ids = await repos.memberships.item_ids(collection.id, scope=scope)
    live = await items.live_ids(list(member_ids), scope)
    return CollectionSummary(collection=collection, item_count=len(live))


async def summarise_all(
    repos: CollectionsRepos,
    items: ItemLookup,
    connections: ConnectionLookup,
    collections: list[Collection],
    scope: ContentFilter,
) -> list[CollectionSummary]:
    """Count each of `collections` as `summarise` does, reading manual ones together.

    Every manual collection's members are read, and checked for being live, in one
    go each, so a page costs the same however many manual collections are on it. A
    smart collection still runs its own search.
    """
    manual = [c for c in collections if c.kind is CollectionKind.MANUAL]
    members = await repos.memberships.item_ids_by_collection(
        [c.id for c in manual], scope=scope
    )
    every = {item for ids in members.values() for item in ids}
    live = set(await items.live_ids(list(every), scope)) if every else set()
    summaries: list[CollectionSummary] = []
    for collection in collections:
        if collection.kind is CollectionKind.MANUAL:
            held = members.get(collection.id, set())
            summaries.append(
                CollectionSummary(collection=collection, item_count=len(held & live))
            )
        else:
            summaries.append(
                await summarise(repos, items, connections, collection, scope)
            )
    return summaries


@dataclass(kw_only=True)
class GetCollectionQuery:
    """Request to fetch a single collection by id."""

    collection_id: uuid.UUID


class GetCollection(
    QueryHandler[CollectionsRepos, GetCollectionQuery, CollectionSummary]
):
    """Fetch a single collection with its live item count."""

    access: ClassVar[Access] = Content(CollectionPermission.COLLECTION_READ)

    def __init__(
        self,
        repos: CollectionsRepos,
        guard: AccessGuard,
        items: ItemLookup,
        checker: DefinitionChecker,
        connections: ConnectionLookup,
    ) -> None:
        super().__init__(repos, guard)
        self._items = items
        self._checker = checker
        self._connections = connections

    async def _handle(
        self, query: GetCollectionQuery, actor: Actor
    ) -> CollectionSummary:
        """Return the collection, or raise `CollectionNotFoundError` if missing."""
        scope = self.scope(actor)
        collection = await self._repos.collections.get(query.collection_id, scope=scope)
        if collection is None:
            raise CollectionNotFoundError(f"Collection {query.collection_id} not found")
        self._guard.assert_can_view(actor, collection.owner_id)
        logger.debug("collection fetched", collection_id=collection.id)
        summary = await summarise(
            self._repos, self._items, self._connections, collection, scope
        )
        if collection.kind is CollectionKind.MANUAL or collection.definition is None:
            return summary
        try:
            if collection.kind is CollectionKind.CONNECTIONS:
                warnings = await self._connections.check(collection.definition, scope)
            else:
                warnings = await self._checker.check(collection.definition, scope)
        except InvalidDefinitionError as exc:
            # No longer valid (for example an item type changed): matches nothing.
            warnings = [DefinitionWarning(path=exc.path, message=str(exc))]
        return replace(summary, warnings=tuple(warnings))
