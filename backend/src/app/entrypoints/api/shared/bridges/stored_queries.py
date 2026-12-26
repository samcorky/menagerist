"""The graph module's view of the searches collections and saved views keep."""

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from app.modules.collections.adapters.persistence.collection_repository import (
    SqlAlchemyCollectionRepository,
)
from app.modules.collections.domain.collection import CollectionKind
from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos
from app.modules.settings.adapters.persistence.setting_value_repository import (
    SqlAlchemySettingValueRepository,
)
from app.modules.views.adapters.persistence.view_repository import (
    SqlAlchemyViewRepository,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.collections.ports.collection_repository import CollectionRepository
    from app.modules.graph.ports.stored_queries import StoredQueries
    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.modules.settings.ports.setting_value_repository import (
        SettingValueRepository,
    )
    from app.modules.views.ports.view_repository import ViewRepository
    from app.shared_kernel.content_filter import ContentFilter


class CollectionStoredQueries:
    """Rewrites smart collections' definitions and collections' totals."""

    def __init__(self, collections: CollectionRepository) -> None:
        self._collections = collections

    async def rewrite(
        self,
        change: Callable[[Any], Any],
        *,
        scope: ContentFilter,
        connection_change: Callable[[Any], Any] | None = None,
    ) -> None:
        """Save each collection `change` alters.

        A collection of connections takes `connection_change` for its search.
        """
        for collection in await self._collections.list_with_stored_queries(scope=scope):
            if collection.kind is CollectionKind.CONNECTIONS:
                definition = (
                    collection.definition
                    if connection_change is None
                    else connection_change(collection.definition)
                )
            else:
                definition = change(collection.definition)
            summary = change(collection.summary)
            if (definition, summary) == (collection.definition, collection.summary):
                continue
            with collection.changing():
                collection.definition = definition
                collection.summary = summary
            await self._collections.save(collection)


class UserSettingsStoredQueries:
    """Rewrites the totals people keep on Home, which read the same fields."""

    KEYS = ("home.totals", "home.cards")

    def __init__(self, values: SettingValueRepository) -> None:
        self._values = values

    async def rewrite(
        self,
        change: Callable[[Any], Any],
        *,
        scope: ContentFilter,
        connection_change: Callable[[Any], Any] | None = None,
    ) -> None:
        """Save each person's Home total `change` alters, keeping when it was set."""
        for row in await self._values.list_of_users(self.KEYS, owner_id=scope.user_id):
            value = change(row.value)
            if value != row.value:
                await self._values.save(replace(row, value=value))


class ViewStoredQueries:
    """Rewrites the filters of saved views, and the connection type they follow."""

    def __init__(self, views: ViewRepository) -> None:
        self._views = views

    async def rewrite(
        self,
        change: Callable[[Any], Any],
        *,
        scope: ContentFilter,
        connection_change: Callable[[Any], Any] | None = None,
    ) -> None:
        """Save each view `change` alters, deleted ones included."""
        for view in await self._views.list_every(scope=scope):
            changed: dict[str, Any] = {}
            if view.filter is not None:
                changed["filter"] = change(view.filter)
            if view.setup.get("connection") is not None:
                # A slug on its own is not a search, so it is asked about as one.
                followed = {
                    "kind": "connection",
                    "relationship": view.setup["connection"],
                }
                changed["connection"] = change(followed)["relationship"]
            setup = {**view.setup, **changed}
            if setup == view.setup:
                continue
            with view.changing():
                view.setup = setup
            await self._views.save(view)


class CombinedStoredQueries:
    """Several keepers of stored searches, rewritten one after another."""

    def __init__(self, *keepers: StoredQueries) -> None:
        self._keepers = keepers

    async def rewrite(
        self,
        change: Callable[[Any], Any],
        *,
        scope: ContentFilter,
        connection_change: Callable[[Any], Any] | None = None,
    ) -> None:
        """Apply `change` to what each keeper holds."""
        for keeper in self._keepers:
            await keeper.rewrite(
                change, scope=scope, connection_change=connection_change
            )


def build_command_graph_repos(session: AsyncSession) -> GraphRepos:
    """Graph repositories for commands, which may need to change stored searches."""
    collections = SqlAlchemyCollectionRepository(session)
    return replace(
        build_graph_repos(session),
        stored_queries=CombinedStoredQueries(
            CollectionStoredQueries(collections),
            UserSettingsStoredQueries(SqlAlchemySettingValueRepository(session)),
            ViewStoredQueries(SqlAlchemyViewRepository(session)),
        ),
    )
