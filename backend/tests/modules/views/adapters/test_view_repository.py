"""One contract for the in-memory and the Postgres saved view repositories."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.modules.views.adapters.persistence.in_memory_view_repository import (
    InMemoryViewRepository,
)
from app.modules.views.adapters.persistence.view_repository import (
    SqlAlchemyViewRepository,
)
from app.modules.views.domain.view import View, ViewKind
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ConflictError
from app.shared_kernel.paging import PageRequest, SortOrder
from app.shared_kernel.slug import Slug

if TYPE_CHECKING:
    from app.modules.views.ports.view_repository import ViewRepository

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)


@pytest.fixture(
    params=["memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def store(request: pytest.FixtureRequest) -> ViewRepository:
    """Each implementation in turn."""
    if request.param == "memory":
        return InMemoryViewRepository()
    return SqlAlchemyViewRepository(request.getfixturevalue("db_session"))


@pytest.fixture
def me() -> ContentFilter:
    """A person no other test has written for."""
    return ContentFilter.of(uuid.uuid7())


def _view(owner: ContentFilter, name: str, kind: ViewKind = ViewKind.MAP) -> View:
    assert owner.user_id is not None
    return View.create(
        name=name,
        slug=Slug(name),
        owner_id=owner.user_id,
        kind=kind,
        setup={"q": name, "filter": {"v": 1}},
    )


async def _names(
    store: ViewRepository, scope: ContentFilter, **query: object
) -> list[str]:
    page = PageRequest(limit=10, sort="name")
    found = await store.list(scope=scope, page=page, **query)  # type: ignore[arg-type]
    return [v.name for v in found.items]


async def test_a_view_reads_back_as_it_was_saved(
    store: ViewRepository, me: ContentFilter
) -> None:
    """By id and by slug, and again once changed."""
    view = _view(me, "Films", ViewKind.CONNECTIONS)
    await store.add(view)
    view.rename("Cinema")
    view.replace_setup(ViewKind.CONNECTIONS, {"q": None, "steps": 2})
    await store.save(view)

    for found in (
        await store.get(view.id, scope=me),
        await store.get_by_slug("films", scope=me),
    ):
        assert found is not None
        assert (found.id, found.name, found.slug, found.owner_id, found.kind) == (
            view.id,
            "Cinema",
            Slug("films"),
            me.user_id,
            ViewKind.CONNECTIONS,
        )
        assert found.setup == {"q": None, "steps": 2}
        assert (found.created_at, found.updated_at) == (
            view.created_at,
            view.updated_at,
        )


async def test_a_slug_is_one_live_views_at_a_time(
    store: ViewRepository, me: ContentFilter
) -> None:
    """Per person, and a rejected write leaves the store usable."""
    first, second = _view(me, "Films"), _view(me, "Other")
    await store.add(first)
    await store.add(second)
    with pytest.raises(ConflictError):
        await store.add(_view(me, "Films"))
    second.rename_slug(Slug("films"))
    with pytest.raises(ConflictError):
        await store.save(second)

    await store.add(_view(ContentFilter.of(uuid.uuid7()), "Films"))
    first.soft_delete()
    await store.save(first)
    await store.save(second)
    found = await store.get_by_slug("films", scope=me)
    assert found is not None
    assert found.id == second.id


async def test_the_list_is_narrowed_and_sorted(
    store: ViewRepository, me: ContentFilter
) -> None:
    """By part of the name, whatever its case and accents, and by kind."""
    for name, kind in (
        ("cafés", ViewKind.MAP),
        ("Books", ViewKind.CONNECTIONS),
        ("Attics", ViewKind.MAP),
    ):
        await store.add(_view(me, name, kind))
    await store.add(_view(ContentFilter.of(uuid.uuid7()), "Cafes"))

    assert await _names(store, me) == ["Attics", "Books", "cafés"]
    assert await _names(store, me, q="CAFE") == ["cafés"]
    assert await _names(store, me, q="  ") == ["Attics", "Books", "cafés"]
    assert await _names(store, me, kind=ViewKind.MAP) == ["Attics", "cafés"]
    first = await store.list(scope=me, page=PageRequest(limit=2, sort="name"))
    assert (first.total, len(first.items)) == (3, 2)
    assert first.next is not None
    for key in ("created_at", "updated_at"):
        page = PageRequest(limit=10, sort=key, order=SortOrder.DESC)
        newest = await store.list(scope=me, page=page)
        assert [v.name for v in newest.items] == ["Attics", "Books", "cafés"]


async def test_deleted_views_are_kept_apart(
    store: ViewRepository, me: ContentFilter
) -> None:
    """Out of every ordinary read, in the deleted list newest first."""
    live, older, newer = (_view(me, n) for n in ("Live", "Older", "Newer"))
    older.deleted_at, newer.deleted_at = NOW, NOW + timedelta(days=1)
    for view in (live, older, newer):
        await store.add(view)

    assert await _names(store, me) == ["Live"]
    assert await store.get(older.id, scope=me) is None
    assert await store.get_by_slug("older", scope=me) is None
    assert await store.get_deleted(live.id, scope=me) is None
    assert await store.get_deleted(older.id, scope=me) is not None
    page = PageRequest(limit=10, sort="deleted_at", order=SortOrder.DESC)
    deleted = await store.list_deleted(scope=me, page=page)
    assert [v.name for v in deleted.items] == ["Newer", "Older"]
    by_name = PageRequest(limit=10, sort="name")
    found = await store.list_deleted(scope=me, page=by_name, q="old")
    assert [v.name for v in found.items] == ["Older"]
    every = await store.list_every(scope=me)
    assert {v.name for v in every} == {"Live", "Older", "Newer"}

    await store.purge(older.id)
    await store.purge(uuid.uuid7())
    assert await store.get_deleted(older.id, scope=me) is None


async def test_nothing_is_read_outside_the_scope(
    store: ViewRepository, me: ContentFilter
) -> None:
    """Another person's view, live or deleted, is as good as absent."""
    live, gone = _view(me, "Live"), _view(me, "Gone")
    gone.deleted_at = NOW
    await store.add(live)
    await store.add(gone)
    other = ContentFilter.of(uuid.uuid7())

    assert await store.get(live.id, scope=other) is None
    assert await store.get_by_slug("live", scope=other) is None
    assert await store.get_deleted(gone.id, scope=other) is None
    assert await store.list_every(scope=other) == []
    assert await _names(store, other) == []
    page = PageRequest(limit=10)
    assert (await store.list_deleted(scope=other, page=page)).items == []
    assert await store.get(live.id, scope=ContentFilter.everyone()) is not None


async def test_the_retention_reads_see_everyones_old_deletions(
    store: ViewRepository, me: ContentFilter
) -> None:
    """Oldest first and up to the limit; a live or recent one is not among them."""
    # Long before any other test's rows.
    cutoff = datetime(1990, 1, 1, tzinfo=UTC)
    views = [_view(ContentFilter.of(uuid.uuid7()), n) for n in ("B", "A", "C")]
    for days, view in zip((2, 3, -1), views, strict=True):
        view.deleted_at = cutoff - timedelta(days=days)
    for view in (*views, _view(me, "Live")):
        await store.add(view)

    assert await store.count_deleted_before(cutoff) == 2
    found = await store.list_deleted_before(cutoff, limit=5)
    assert [v.name for v in found] == ["A", "B"]
    assert len(await store.list_deleted_before(cutoff, limit=1)) == 1
