"""The search module's view of the modules that own what it finds.

Each source asks the owner's own use case, so the owner keeps its permission
checks, content filtering and accent folding. A source the actor may not use
raises `ForbiddenError` from that use case, which the search treats as "leave
this kind out".
"""

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import Depends

from app.entrypoints.api.shared.settings_reader import get_settings_reader
from app.modules.collections.adapters.api.dependencies import (
    get_list_collections_use_case,
    get_resolve_collection_use_case,
)
from app.modules.collections.application.list_collections import (
    ListCollections,
    ListCollectionsQuery,
)
from app.modules.collections.application.resolve_collection import (
    ResolveCollection,
    ResolveCollectionQuery,
)
from app.modules.examples.adapters.api.dependencies import (
    get_list_example_entities_use_case,
    get_list_example_packs_use_case,
)
from app.modules.examples.application.list_example_entities import (
    ListExampleEntities,
    ListExampleEntitiesQuery,
)
from app.modules.examples.application.list_example_packs import (
    ListExamplePacks,
    ListExamplePacksQuery,
)
from app.modules.graph.adapters.api.dependencies import (
    get_list_node_types_use_case,
    get_list_nodes_use_case,
)
from app.modules.graph.application.list_node_types import (
    ListNodeTypes,
    ListNodeTypesQuery,
)
from app.modules.graph.application.list_nodes import ListNodes, ListNodesQuery
from app.modules.identity.adapters.api.dependencies import get_list_users_use_case
from app.modules.identity.application.list_users import ListUsers, ListUsersQuery
from app.modules.presets.adapters.api.dependencies import get_list_presets_use_case
from app.modules.presets.application.list_presets import ListPresets, ListPresetsQuery
from app.modules.scheduling.adapters.api.dependencies import get_list_jobs_use_case
from app.modules.scheduling.application.list_jobs import ListJobs, ListJobsQuery
from app.modules.search.application.setting_keys import HIDE_EXAMPLES
from app.modules.search.domain.search_hit import SearchHit, SearchKind
from app.modules.settings.adapters.api.dependencies import (
    get_list_my_settings_use_case,
    get_list_settings_use_case,
)
from app.modules.settings.application.list_my_settings import (
    ListMySettings,
    ListMySettingsQuery,
)
from app.modules.settings.application.list_settings import (
    ListSettings,
    ListSettingsQuery,
)
from app.modules.views.adapters.api.dependencies import get_list_views_use_case
from app.modules.views.application.list_views import ListViews, ListViewsQuery
from app.platform.config import get_server_settings
from app.shared_kernel.errors import ForbiddenError
from app.shared_kernel.paging import MAX_PAGE_ROWS
from app.shared_kernel.text import fold

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.modules.graph.application.connection_matches import ConnectionMatch
    from app.modules.search.ports.search_source import SearchSource
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.paging import Cursor, Page
    from app.shared_kernel.settings import SettingsReader

# Item types, saved fields and saved views are few. The search wants every match, not
# the first few in id order, since it ranks them itself and the best one may be the
# last. So their list is asked for the matches (`q`) a page at a time, up to a cap.
_MATCH_PAGE = 100
_MATCH_CAP = 10_000


async def _every_match[Row](
    read: Callable[[Cursor | None], Awaitable[Page[Row]]],
) -> list[Row]:
    """Every row a list returns for a text search, read a page at a time up to a cap."""
    rows: list[Row] = []
    after: Cursor | None = None
    while len(rows) < _MATCH_CAP:
        page = await read(after)
        rows.extend(page.items)
        if page.next is None:
            break
        after = page.next
    return rows


def _mentions(query: str, *texts: str | None) -> bool:
    needle = fold(query.strip())
    return any(needle in fold(text) for text in texts if text)


class ItemSource:
    """Items, matched by the graph module on name, description and field values.

    Given a collection, the items in it are fetched on their own, so a good match
    there is not crowded out by better-scoring ones elsewhere, then marked.
    """

    kind = SearchKind.ITEM

    def __init__(
        self,
        use_case: ListNodes,
        resolver: ResolveCollection,
        examples: ListExampleEntities,
        reader: SettingsReader,
    ) -> None:
        self._use_case = use_case
        self._resolver = resolver
        self._examples = examples
        self._reader = reader

    async def _hidden(self, actor: Actor) -> frozenset[Any] | None:
        """The person's example items, when they have asked for them to be left out.

        Left out inside the search, before it ranks and cuts, so the examples never
        use up the rows a real match could have had. Someone who may not read example
        packs has no examples to hide.
        """
        if not await self._reader.get(HIDE_EXAMPLES, user_id=actor.id):
            return None
        try:
            found = await self._examples.handle(ListExampleEntitiesQuery(), actor)
        except ForbiddenError:
            return None
        return frozenset(found.item_ids)

    async def find(
        self, query: str, limit: int, actor: Actor, *, collection: str | None = None
    ) -> list[SearchHit]:
        """Return items matching `query`, marking those in `collection`."""
        hidden = await self._hidden(actor)
        members: list[Any] = []
        matches: dict[Any, ConnectionMatch] = {}
        if collection is not None:
            collection_id = await self._resolver.handle(
                ResolveCollectionQuery(id_or_slug=collection), actor
            )
            in_collection = await self._use_case.handle(
                ListNodesQuery(
                    q=query,
                    limit=limit,
                    collection=collection_id,
                    connections=True,
                    exclude_ids=hidden,
                ),
                actor,
            )
            members = in_collection.items
            matches.update(in_collection.connection_matches)
        elsewhere = await self._use_case.handle(
            ListNodesQuery(q=query, limit=limit, connections=True, exclude_ids=hidden),
            actor,
        )
        matches.update(elsewhere.connection_matches)
        member_ids = {node.id for node in members}
        nodes = members + [
            node for node in elsewhere.items if node.id not in member_ids
        ]
        return [
            SearchHit(
                kind=self.kind,
                ref=str(node.id),
                title=node.name,
                description=node.description,
                group=node.type,
                attributes=node.attributes,
                via_item=matches[node.id].item if node.id in matches else None,
                via_text=matches[node.id].text if node.id in matches else None,
                in_collection=node.id in member_ids,
                favourite=node.favourite,
            )
            for node in nodes
        ]


class CollectionSource:
    """Collections, matched by the collections module on name and description."""

    kind = SearchKind.COLLECTION

    def __init__(self, use_case: ListCollections) -> None:
        self._use_case = use_case

    async def find(
        self, query: str, limit: int, actor: Actor, *, collection: str | None = None
    ) -> list[SearchHit]:
        """Return collections matching `query`."""
        result = await self._use_case.handle(
            ListCollectionsQuery(q=query, limit=limit), actor
        )
        return [
            SearchHit(
                kind=self.kind,
                ref=str(summary.collection.id),
                title=summary.collection.name,
                description=summary.collection.description,
                slug=str(summary.collection.slug),
                item_count=summary.item_count,
                favourite=summary.collection.favourite,
            )
            for summary in result.items
        ]


class ViewSource:
    """Saved views, matched by the views module on name."""

    kind = SearchKind.VIEW

    def __init__(self, use_case: ListViews) -> None:
        self._use_case = use_case

    async def find(
        self, query: str, limit: int, actor: Actor, *, collection: str | None = None
    ) -> list[SearchHit]:
        """Return the person's views matching `query`."""
        views = await _every_match(
            lambda after: self._use_case.handle(
                ListViewsQuery(after=after, limit=_MATCH_PAGE, q=query), actor
            )
        )
        return [
            SearchHit(
                kind=self.kind,
                ref=str(view.id),
                title=view.name,
                slug=str(view.slug),
                group=view.kind.value,
            )
            for view in views
        ]


class ItemTypeSource:
    """Item types, matched by the graph module on label, slug and description."""

    kind = SearchKind.ITEM_TYPE

    def __init__(self, use_case: ListNodeTypes) -> None:
        self._use_case = use_case

    async def find(
        self, query: str, limit: int, actor: Actor, *, collection: str | None = None
    ) -> list[SearchHit]:
        """Return item types matching `query`."""
        types = await _every_match(
            lambda after: self._use_case.handle(
                ListNodeTypesQuery(after=after, limit=_MATCH_PAGE, q=query), actor
            )
        )
        return [
            SearchHit(
                kind=self.kind,
                ref=str(node_type.slug),
                title=node_type.label,
                description=node_type.description,
            )
            for node_type in types
        ]


class SavedFieldSource:
    """Saved fields, field sets and choice lists, matched on label and description."""

    kind = SearchKind.SAVED_FIELD

    def __init__(self, use_case: ListPresets) -> None:
        self._use_case = use_case

    async def find(
        self, query: str, limit: int, actor: Actor, *, collection: str | None = None
    ) -> list[SearchHit]:
        """Return the actor's saved fields matching `query`."""
        presets = await _every_match(
            lambda after: self._use_case.handle(
                ListPresetsQuery(after=after, limit=_MATCH_PAGE, q=query), actor
            )
        )
        return [
            SearchHit(
                kind=self.kind,
                ref=str(preset.id),
                title=preset.label,
                description=preset.description,
                group=preset.kind,
            )
            for preset in presets
        ]


class ExamplePackSource:
    """Example packs, matched on name and description."""

    kind = SearchKind.EXAMPLE_PACK

    def __init__(self, use_case: ListExamplePacks) -> None:
        self._use_case = use_case

    async def find(
        self, query: str, limit: int, actor: Actor, *, collection: str | None = None
    ) -> list[SearchHit]:
        """Return example packs matching `query`."""
        packs = await self._use_case.handle(ListExamplePacksQuery(), actor)
        return [
            SearchHit(
                kind=self.kind,
                ref=status.summary.id,
                title=status.summary.name,
                description=status.summary.description,
            )
            for status in packs
            if _mentions(query, status.summary.name, status.summary.description)
        ]


class UserSource:
    """Accounts, matched on username, display name and role, for administrators only.

    `ListUsers` refuses anyone without `identity:user:list`, which the search treats
    as "leave this kind out", so nobody else sees a hint that users are searched.
    """

    kind = SearchKind.USER

    def __init__(self, use_case: ListUsers) -> None:
        self._use_case = use_case

    async def find(
        self, query: str, limit: int, actor: Actor, *, collection: str | None = None
    ) -> list[SearchHit]:
        """Return accounts matching `query`.

        Only an id, the names, the role and the picture version leave.
        """
        # An instance has few accounts: one page, the most a page holds, has them all.
        listings = (
            await self._use_case.handle(
                ListUsersQuery(q=query, limit=MAX_PAGE_ROWS), actor
            )
        ).items
        return [
            SearchHit(
                kind=self.kind,
                ref=str(listing.user.id),
                title=listing.user.display_name,
                description=f"@{listing.user.username}",
                group=listing.user.role.value,
                avatar_version=(
                    listing.user.avatar.version if listing.user.avatar else None
                ),
            )
            for listing in listings
        ]


class SettingSource:
    """Instance settings, matched on title, description and section."""

    kind = SearchKind.SETTING

    def __init__(self, use_case: ListSettings) -> None:
        self._use_case = use_case

    async def find(
        self, query: str, limit: int, actor: Actor, *, collection: str | None = None
    ) -> list[SearchHit]:
        """Return settings matching `query`."""
        settings = await self._use_case.handle(ListSettingsQuery(), actor)
        return [
            SearchHit(
                kind=self.kind,
                ref=setting.descriptor.key,
                title=setting.descriptor.title,
                description=setting.descriptor.description,
                group=setting.descriptor.group,
                group_title=setting.descriptor.group_title,
            )
            for setting in settings
            if _mentions(
                query,
                setting.descriptor.title,
                setting.descriptor.description,
                setting.descriptor.group_title,
            )
        ]


class PreferenceSource:
    """The person's own preferences, matched like settings; hidden ones never show."""

    kind = SearchKind.PREFERENCE

    def __init__(self, use_case: ListMySettings) -> None:
        self._use_case = use_case

    async def find(
        self, query: str, limit: int, actor: Actor, *, collection: str | None = None
    ) -> list[SearchHit]:
        """Return the actor's preferences matching `query`."""
        preferences = await self._use_case.handle(ListMySettingsQuery(), actor)
        return [
            SearchHit(
                kind=self.kind,
                ref=preference.descriptor.key,
                title=preference.descriptor.title,
                description=preference.descriptor.description,
                group=preference.descriptor.group,
                group_title=preference.descriptor.group_title,
            )
            for preference in preferences
            if not preference.descriptor.hidden
            and _mentions(
                query,
                preference.descriptor.title,
                preference.descriptor.description,
                preference.descriptor.group_title,
            )
        ]


class ScheduledTaskSource:
    """Scheduled tasks, matched on title and description."""

    kind = SearchKind.SCHEDULED_TASK

    def __init__(self, use_case: ListJobs) -> None:
        self._use_case = use_case

    async def find(
        self, query: str, limit: int, actor: Actor, *, collection: str | None = None
    ) -> list[SearchHit]:
        """Return scheduled tasks matching `query`."""
        statuses = await _every_match(
            lambda after: self._use_case.handle(
                ListJobsQuery(
                    after=after,
                    limit=_MATCH_PAGE,
                    q=query,
                    now=datetime.now(UTC),
                    timezone=get_server_settings().time_zone.key,
                ),
                actor,
            )
        )
        return [
            SearchHit(
                kind=self.kind,
                ref=status.definition.job_key,
                title=status.definition.title,
                description=status.definition.description,
            )
            for status in statuses
        ]


def get_search_sources(
    nodes: Annotated[ListNodes, Depends(get_list_nodes_use_case)],
    resolver: Annotated[ResolveCollection, Depends(get_resolve_collection_use_case)],
    collections: Annotated[ListCollections, Depends(get_list_collections_use_case)],
    views: Annotated[ListViews, Depends(get_list_views_use_case)],
    node_types: Annotated[ListNodeTypes, Depends(get_list_node_types_use_case)],
    presets: Annotated[ListPresets, Depends(get_list_presets_use_case)],
    packs: Annotated[ListExamplePacks, Depends(get_list_example_packs_use_case)],
    users: Annotated[ListUsers, Depends(get_list_users_use_case)],
    settings: Annotated[ListSettings, Depends(get_list_settings_use_case)],
    preferences: Annotated[ListMySettings, Depends(get_list_my_settings_use_case)],
    jobs: Annotated[ListJobs, Depends(get_list_jobs_use_case)],
    examples: Annotated[
        ListExampleEntities, Depends(get_list_example_entities_use_case)
    ],
    reader: Annotated[SettingsReader, Depends(get_settings_reader)],
) -> list[SearchSource]:
    """Return one source per kind, each backed by its owner's use case."""
    return [
        ItemSource(nodes, resolver, examples, reader),
        CollectionSource(collections),
        ViewSource(views),
        ItemTypeSource(node_types),
        SavedFieldSource(presets),
        ExamplePackSource(packs),
        UserSource(users),
        PreferenceSource(preferences),
        SettingSource(settings),
        ScheduledTaskSource(jobs),
    ]
