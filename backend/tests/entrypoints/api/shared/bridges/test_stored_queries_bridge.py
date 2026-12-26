import uuid
from typing import TYPE_CHECKING

import pytest

from app.entrypoints.api.shared.bridges.stored_queries import (
    CollectionStoredQueries,
    CombinedStoredQueries,
    UserSettingsStoredQueries,
    ViewStoredQueries,
    build_command_graph_repos,
)
from app.modules.collections.adapters.persistence import (
    in_memory_collection_repository as in_memory,
)
from app.modules.collections.adapters.persistence.collection_repository import (
    SqlAlchemyCollectionRepository,
)
from app.modules.collections.domain.collection import Collection
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.query import rename_connection_search, rename_relationship
from app.modules.settings.adapters.persistence.in_memory_setting_value_repository import (  # noqa: E501
    InMemorySettingValueRepository,
)
from app.modules.settings.domain.setting import (
    SettingScope,
    SettingValue,
    StoredSetting,
)
from app.modules.views.adapters.persistence.in_memory_view_repository import (
    InMemoryViewRepository,
)
from app.modules.views.adapters.persistence.view_repository import (
    SqlAlchemyViewRepository,
)
from app.modules.views.domain.view import View, ViewKind
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.slug import Slug

if TYPE_CHECKING:
    from typing import Any

    from sqlalchemy.ext.asyncio import AsyncSession


def _search(relationship: str) -> dict[str, object]:
    return {"kind": "connection", "mode": "exists", "relationship": relationship}


def _smart(owner: uuid.UUID, name: str, relationship: str) -> Collection:
    return Collection.create(
        name=name,
        slug=Slug(f"{name}-{owner}"),
        owner_id=owner,
        definition=_search(relationship),
    )


def _change(stored: Any) -> Any:  # noqa: ANN401
    return rename_relationship(stored, "wrote", "written-by")


async def test_only_collections_the_change_alters_are_saved() -> None:
    """A search that follows the old name is saved, deleted ones included."""
    owner = uuid.uuid7()
    collections = in_memory.InMemoryCollectionRepository()
    named = _smart(owner, "Written", "wrote")
    other = _smart(owner, "Directed", "directed")
    gone = _smart(owner, "Gone", "wrote")
    gone.soft_delete()
    for collection in (named, other, gone):
        await collections.add(collection)
    before = other.updated_at

    await CollectionStoredQueries(collections).rewrite(
        _change, scope=ContentFilter.of(owner)
    )

    assert named.definition == _search("written-by")
    assert gone.definition == _search("written-by")
    assert (other.definition, other.updated_at) == (_search("directed"), before)


def _connection_search(slug: str) -> dict[str, Any]:
    return {
        "v": 1,
        "where": {
            "op": "and",
            "children": [
                {"kind": "type", "in": [slug, "other"]},
                {"kind": "field", "type": slug, "key": "part", "op": "=", "value": 1},
                {
                    "kind": "field",
                    "type": "other",
                    "key": "part",
                    "op": "=",
                    "value": 2,
                },
            ],
        },
        "sort": [
            {"by": "field", "type": slug, "key": "part"},
            {"by": "distance", "type": slug, "key": "spot"},
            {"by": "created"},
        ],
    }


async def test_a_collection_of_connections_follows_a_renamed_connection_type() -> None:
    """Its type, field and sort names move; an item search's `change` is not used."""
    owner = uuid.uuid7()
    collections = in_memory.InMemoryCollectionRepository()
    stars = Collection.create(
        name="Stars",
        slug=Slug(f"stars-{owner}"),
        owner_id=owner,
        definition=_connection_search("wrote"),
        connections=True,
    )
    await collections.add(stars)
    keeper = CollectionStoredQueries(collections)

    await keeper.rewrite(
        _change,
        scope=ContentFilter.of(owner),
        connection_change=lambda stored: rename_connection_search(
            stored, "wrote", "written-by"
        ),
    )
    assert stars.definition == _connection_search("written-by")

    # Without a change for connection searches they are left as they were.
    await keeper.rewrite(
        lambda stored: rename_connection_search(stored, "written-by", "again"),
        scope=ContentFilter.of(owner),
    )
    assert stars.definition == _connection_search("written-by")


def test_a_connection_search_without_the_old_name_is_unchanged() -> None:
    """Other types, and values that only look like the name, are left alone."""
    search = {
        "v": 1,
        "where": {"op": "and", "children": [{"kind": "name", "q": "wrote"}]},
    }

    assert rename_connection_search(search, "wrote", "written-by") == search
    assert rename_connection_search("wrote", "wrote", "written-by") == "wrote"


@pytest.mark.integration
async def test_a_rename_reaches_the_stored_rows(db_session: AsyncSession) -> None:
    """The SQL adapters move connections, subtypes and saved searches."""
    owner = uuid.uuid7()
    scope = ContentFilter.of(owner)
    repos = build_command_graph_repos(db_session)
    collections = SqlAlchemyCollectionRepository(db_session)
    ends = [Node.create(owner_id=owner, name=name) for name in ("a", "b")]
    for node in ends:
        await repos.nodes.add(node)
    child = EdgeType.create(
        owner_id=owner, slug="co-wrote", label="Co-wrote", parent="wrote"
    )
    await repos.edge_types.add(child)
    edge = Edge.create(
        owner_id=owner, source_id=ends[0].id, target_id=ends[1].id, type="wrote"
    )
    await repos.edges.add(edge)
    smart = _smart(owner, f"Written {owner}", "wrote")
    await collections.add(smart)
    views = SqlAlchemyViewRepository(db_session)
    view = _view(owner, "Written", connection="wrote")
    await views.add(view)
    await db_session.flush()

    assert await repos.edges.retype("wrote", "written-by", scope=scope) == 1
    await repos.edge_types.reparent("wrote", "written-by", scope=scope)
    assert repos.stored_queries is not None
    await repos.stored_queries.rewrite(_change, scope=scope)
    await db_session.flush()
    db_session.expire_all()

    moved = await repos.edges.get(edge.id, scope=scope)
    subtype = await repos.edge_types.get(child.id, scope=scope)
    saved = await collections.get(smart.id, scope=scope)
    assert moved is not None
    assert subtype is not None
    assert saved is not None
    assert (moved.type, subtype.parent) == ("written-by", "written-by")
    assert saved.definition == _search("written-by")
    drawn = await views.get(view.id, scope=scope)
    assert drawn is not None
    assert drawn.setup["connection"] == "written-by"


def _view(owner: uuid.UUID, name: str, **setup: Any) -> View:  # noqa: ANN401
    return View.create(
        name=name,
        slug=Slug(name),
        owner_id=owner,
        kind=ViewKind.CONNECTIONS,
        setup=setup,
    )


async def test_a_saved_view_follows_a_renamed_connection_type() -> None:
    """In its filter and the type it keeps to; one that names neither is not saved."""
    owner = uuid.uuid7()
    views = InMemoryViewRepository()
    filtered = _view(owner, "Filtered", filter=_search("wrote"), connection=None)
    followed = _view(owner, "Followed", connection="wrote")
    followed.soft_delete()
    other = _view(owner, "Other", connection="directed", q="wrote")
    theirs = _view(uuid.uuid7(), "Theirs", connection="wrote")
    for view in (filtered, followed, other, theirs):
        await views.add(view)
    before = other.updated_at

    await ViewStoredQueries(views).rewrite(_change, scope=ContentFilter.of(owner))

    assert filtered.setup == {"filter": _search("written-by"), "connection": None}
    assert followed.setup == {"connection": "written-by"}
    assert (other.setup, other.updated_at) == (
        {"connection": "directed", "q": "wrote"},
        before,
    )
    assert theirs.setup == {"connection": "wrote"}


def _home(
    owner: uuid.UUID | None, key: str, type_: str, scope: SettingScope
) -> StoredSetting:
    total: SettingValue = {
        "fn": "sum",
        "on": "connections",
        "type": type_,
        "key": "paid",
    }
    value: SettingValue = (
        {"automatic": False, "measures": [total]}
        if key == "home.totals"
        else [{"id": str(uuid.uuid7()), "title": "Paid", "measures": [total]}]
    )
    return StoredSetting.create(
        scope=scope, owner_id=owner, key=key, value=value, updated_by=None
    )


async def test_the_totals_on_home_follow_a_rename() -> None:
    """Both Home settings of the people in scope move; others and other keys stay."""
    ann, bob = uuid.uuid7(), uuid.uuid7()
    values = InMemorySettingValueRepository()
    for owner in (ann, bob):
        for key in ("home.totals", "home.cards"):
            await values.save(_home(owner, key, "wrote", SettingScope.USER))
    await values.save(_home(ann, "other.key", "wrote", SettingScope.USER))
    await values.save(_home(None, "home.totals", "wrote", SettingScope.INSTANCE))

    await UserSettingsStoredQueries(values).rewrite(
        _change, scope=ContentFilter.of(ann)
    )

    def read(row: StoredSetting | None) -> str:
        assert row is not None
        return str(row.value)

    assert "written-by" in read(await values.get(SettingScope.USER, ann, "home.totals"))
    assert "written-by" in read(await values.get(SettingScope.USER, ann, "home.cards"))
    assert "wrote" in read(await values.get(SettingScope.USER, bob, "home.totals"))
    assert "wrote" in read(await values.get(SettingScope.USER, ann, "other.key"))
    assert "wrote" in read(await values.get(SettingScope.INSTANCE, None, "home.totals"))


async def test_a_type_shared_with_everyone_moves_every_persons_totals() -> None:
    """An unowned type is the same for all, so everyone's Home follows it."""
    ann, bob = uuid.uuid7(), uuid.uuid7()
    values = InMemorySettingValueRepository()
    for owner in (ann, bob):
        await values.save(_home(owner, "home.totals", "wrote", SettingScope.USER))

    await UserSettingsStoredQueries(values).rewrite(
        _change, scope=ContentFilter.everyone()
    )

    rows = await values.list_of_users(["home.totals"])
    assert len(rows) == 2
    assert all("written-by" in str(row.value) for row in rows)


async def test_every_keeper_of_stored_searches_is_rewritten() -> None:
    """Collections and Home are rewritten by one call."""
    owner = uuid.uuid7()
    collections = in_memory.InMemoryCollectionRepository()
    smart = _smart(owner, "Written", "wrote")
    await collections.add(smart)
    values = InMemorySettingValueRepository()
    await values.save(_home(owner, "home.totals", "wrote", SettingScope.USER))

    await CombinedStoredQueries(
        CollectionStoredQueries(collections), UserSettingsStoredQueries(values)
    ).rewrite(_change, scope=ContentFilter.of(owner))

    assert smart.definition == _search("written-by")
    row = await values.get(SettingScope.USER, owner, "home.totals")
    assert row is not None
    assert "written-by" in str(row.value)
