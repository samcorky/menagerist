"""The saved view use cases over in-memory adapters."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.modules.views.adapters.persistence.in_memory_filter_checker import (
    InMemoryFilterChecker,
)
from app.modules.views.adapters.persistence.in_memory_view_repository import (
    InMemoryViewRepository,
)
from app.modules.views.application.create_view import CreateView, CreateViewCommand
from app.modules.views.application.delete_view import DeleteView, DeleteViewCommand
from app.modules.views.application.get_view import CheckedView, GetView, GetViewQuery
from app.modules.views.application.list_deleted_views import (
    ListDeletedViews,
    ListDeletedViewsQuery,
)
from app.modules.views.application.list_views import ListViews, ListViewsQuery, ViewSort
from app.modules.views.application.purge_deleted_view import (
    PurgeDeletedView,
    PurgeDeletedViewCommand,
)
from app.modules.views.application.purge_expired_views import (
    PurgeExpiredViews,
    PurgeExpiredViewsCommand,
)
from app.modules.views.application.restore_view import RestoreView, RestoreViewCommand
from app.modules.views.application.update_view import UpdateView, UpdateViewCommand
from app.modules.views.domain.errors import InvalidViewError, ViewNotFoundError
from app.modules.views.domain.view import View, ViewKind
from app.modules.views.domain.view_warning import ViewWarning
from app.modules.views.ports.unit_of_work import ViewsRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR, Actor
from app.shared_kernel.errors import ConflictError, ValidationError
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork

ME = Actor(id=uuid.uuid7())
OTHER = Actor(id=uuid.uuid7())
FILTER: dict[str, Any] = {"v": 1, "where": {"op": "and", "children": []}}


class Views:
    """Every use case over one in-memory store."""

    def __init__(self) -> None:
        self.store = InMemoryViewRepository()
        self.repos = ViewsRepos(views=self.store)
        self.uow = InMemoryUnitOfWork(self.repos)
        self.checker = InMemoryFilterChecker()
        self.guard = InMemoryAccessGuard()

    async def create(
        self,
        name: str = "Films",
        actor: Actor = ME,
        *,
        slug: str | None = None,
        kind: ViewKind = ViewKind.MAP,
        setup: dict[str, Any] | None = None,
    ) -> View:
        """Save a view, a map unless told."""
        return await CreateView(self.uow, self.guard, self.checker).handle(
            CreateViewCommand(name=name, slug=slug, kind=kind, setup=setup or {}), actor
        )

    async def update(self, view: View, actor: Actor = ME, **changes: object) -> View:
        """Change a view."""
        return await UpdateView(self.uow, self.guard, self.checker).handle(
            UpdateViewCommand(view_id=view.id, **changes),  # type: ignore[arg-type]
            actor,
        )

    async def get(self, wanted: uuid.UUID | str, actor: Actor = ME) -> CheckedView:
        """Read a view with its warnings."""
        return await GetView(self.repos, self.guard, self.checker).handle(
            GetViewQuery(id_or_slug=wanted), actor
        )

    async def delete(self, view: View, actor: Actor = ME) -> None:
        """Delete a view."""
        await DeleteView(self.uow, self.guard).handle(
            DeleteViewCommand(view_id=view.id), actor
        )

    async def restore(self, view: View, actor: Actor = ME) -> View:
        """Bring a deleted view back."""
        return await RestoreView(self.uow, self.guard).handle(
            RestoreViewCommand(view_id=view.id), actor
        )

    async def purge(self, view: View, actor: Actor = ME) -> None:
        """Delete a deleted view for good."""
        await PurgeDeletedView(self.uow, self.guard).handle(
            PurgeDeletedViewCommand(view_id=view.id), actor
        )

    async def names(self, actor: Actor = ME, **query: Any) -> list[str]:  # noqa: ANN401
        """The names listed, in order."""
        page = await ListViews(self.repos, self.guard).handle(
            ListViewsQuery(sort=ViewSort.NAME, **query), actor
        )
        return [v.name for v in page.items]

    async def deleted(self, actor: Actor = ME) -> list[str]:
        """The names in the deleted list, in order."""
        page = await ListDeletedViews(self.repos, self.guard).handle(
            ListDeletedViewsQuery(), actor
        )
        return [v.name for v in page.items]


@pytest.fixture
def views() -> Views:
    """A fresh store with every use case over it."""
    return Views()


async def test_a_view_is_saved_and_read_by_id_or_slug(views: Views) -> None:
    """The name is trimmed, gives the slug, and both find it."""
    view = await views.create("  Ridley Scott films ", setup={"filter": FILTER})

    assert (view.name, view.slug.value) == ("Ridley Scott films", "ridley-scott-films")
    assert view.owner_id == ME.id
    assert views.uow.committed
    assert (await views.get(view.id)).view is view
    assert (await views.get("ridley-scott-films")).view is view


@pytest.mark.parametrize("name", ["", "   ", "x" * 121])
async def test_a_name_must_be_1_to_120_characters(views: Views, name: str) -> None:
    """The same goes for a new view and a renamed one."""
    with pytest.raises(InvalidViewError, match="1 to 120"):
        await views.create(name)
    view = await views.create()
    with pytest.raises(InvalidViewError, match="1 to 120"):
        await views.update(view, name=name)


async def test_a_derived_slug_avoids_ones_in_use(views: Views) -> None:
    """Another person's do not count, and "deleted" is a path of the API's own."""
    assert (await views.create("Films")).slug.value == "films"
    assert (await views.create("Films")).slug.value == "films-2"
    assert (await views.create("Films", OTHER)).slug.value == "films"
    assert (await views.create("Deleted")).slug.value == "deleted-2"
    assert (await views.create("映画")).slug.value == "view"


async def test_a_given_slug_must_be_usable_and_free(views: Views) -> None:
    """An unusable one is refused in words; a taken one is a conflict."""
    assert (await views.create(slug="My Films!")).slug.value == "my-films"
    with pytest.raises(ConflictError, match="'my-films' already exists"):
        await views.create(slug="my-films")
    for slug in ("", "deleted", str(uuid.uuid7()), "x" * 121):
        with pytest.raises(InvalidViewError, match="slug"):
            await views.create(slug=slug)


async def test_a_setup_must_be_storable_and_its_filter_a_search(views: Views) -> None:
    """Both are checked when it is saved and when it is changed."""
    broken = {"filter": {"v": 1, "where": 3}}
    huge = {"q": "x" * 40_000}
    with pytest.raises(InvalidViewError, match="Expected an object"):
        await views.create(setup=broken)
    with pytest.raises(InvalidViewError, match="A view can be up to 32 KiB"):
        await views.create(setup=huge)
    view = await views.create(setup={"q": "alien"})
    for setup in (broken, huge):
        with pytest.raises(InvalidViewError):
            await views.update(view, setup=setup)
    assert view.setup == {"q": "alien"}


async def test_a_filter_may_be_as_deep_as_any_search(views: Views) -> None:
    """Being inside a view does not cost it a level: this one is as deep as may be."""
    money = [{"value": 1.5, "currency": "GBP"}]
    group: dict[str, Any] = {"op": "and", "children": [{"value": money}]}
    for _ in range(3):
        group = {"op": "and", "children": [group]}

    await views.create(setup={"filter": {"v": 1, "where": group}})

    deeper = {"op": "and", "children": [group]}
    with pytest.raises(InvalidViewError, match="12 levels"):
        await views.create(setup={"filter": {"v": 1, "where": deeper}})


@pytest.mark.parametrize("name", ["a\x00b", "a\ud800"])
async def test_a_name_that_cannot_be_stored_is_refused(views: Views, name: str) -> None:
    """In words, not as a failure of the database."""
    with pytest.raises(InvalidViewError, match="A view name"):
        await views.create(name)


async def test_a_view_is_changed_in_parts(views: Views) -> None:
    """Renaming leaves the link alone; the slug follows only when asked to."""
    view = await views.create("Films", setup={"q": "alien"})

    await views.update(view, name="Cinema")
    assert (view.name, view.slug.value) == ("Cinema", "films")
    await views.update(view, regenerate_slug=True)
    assert view.slug.value == "cinema"
    # Its own slug is not taken by another.
    await views.update(view, regenerate_slug=True)
    await views.update(view, slug="cinema")
    assert view.slug.value == "cinema"
    await views.update(view, setup={"q": "blade"})
    assert view.setup == {"q": "blade"}


async def test_saving_what_is_there_already_changes_nothing(views: Views) -> None:
    """Its last-changed time stays as it was."""
    view = await views.create("Films", setup={"q": "alien"})
    before = view.updated_at

    await views.update(view, name="Films", slug="films", setup={"q": "alien"})

    assert view.updated_at == before


async def test_changes_that_make_no_sense_are_refused(views: Views) -> None:
    """Another kind, a slug twice over, or one that is in use."""
    view = await views.create("Films")
    await views.create("Taken")
    with pytest.raises(InvalidViewError, match="another kind"):
        await views.update(view, kind=ViewKind.CONNECTIONS, setup={})
    with pytest.raises(InvalidViewError, match="either a slug or"):
        await views.update(view, slug="a", regenerate_slug=True)
    with pytest.raises(ConflictError):
        await views.update(view, slug="taken")


async def test_a_filter_that_no_longer_applies_says_so(views: Views) -> None:
    """The view still opens, whether part of it is stale or none of it is valid."""
    stale = ViewWarning(path="where.children[0]", message="No such field.")
    view = await views.create(setup={"filter": FILTER})
    plain = await views.create(setup={"q": "alien"})
    views.checker.warnings = [stale]

    assert (await views.get(view.id)).warnings == (stale,)
    assert (await views.get(plain.id)).warnings == ()
    view.setup = {"filter": {"where": 3}}
    [warning] = (await views.get(view.id)).warnings
    assert "Expected an object" in warning.message


async def test_the_list_is_the_persons_own(views: Views) -> None:
    """It is narrowed by name and by kind."""
    await views.create("Films")
    await views.create("Family", kind=ViewKind.CONNECTIONS)
    await views.create("Theirs", OTHER)

    assert await views.names() == ["Family", "Films"]
    assert await views.names(q="FIL") == ["Films"]
    assert await views.names(kind=ViewKind.CONNECTIONS) == ["Family"]


async def test_a_view_can_be_deleted_and_brought_back(views: Views) -> None:
    """It comes back as it was, unless its slug has been taken since."""
    view = await views.create("Films", setup={"q": "alien"})
    await views.delete(view)
    assert await views.names() == []
    assert await views.deleted() == ["Films"]

    again = await views.create("Films")
    assert again.slug.value == "films"
    with pytest.raises(ConflictError, match="Rename or delete it"):
        await views.restore(view)
    await views.delete(again)
    assert (await views.restore(view)).setup == {"q": "alien"}
    assert await views.names() == ["Films"]


async def test_only_a_deleted_view_can_be_purged(views: Views) -> None:
    """A live one is not found, and a purged one is gone for good."""
    view = await views.create()
    with pytest.raises(ViewNotFoundError):
        await views.purge(view)
    await views.delete(view)
    await views.purge(view)
    with pytest.raises(ViewNotFoundError):
        await views.restore(view)


async def test_another_persons_view_is_not_found(views: Views) -> None:
    """Whatever is asked of it."""
    view = await views.create()
    for attempt in (views.get(view.id, OTHER), views.get(view.slug.value, OTHER)):
        with pytest.raises(ViewNotFoundError):
            await attempt
    with pytest.raises(ViewNotFoundError):
        await views.update(view, OTHER, name="Mine")
    with pytest.raises(ViewNotFoundError):
        await views.delete(view, OTHER)
    await views.delete(view)
    for refused in (views.restore(view, OTHER), views.purge(view, OTHER)):
        with pytest.raises(ViewNotFoundError):
            await refused
    assert await views.deleted(OTHER) == []


async def test_the_retention_purge_takes_only_old_deletions(views: Views) -> None:
    """Everyone's, in batches; a dry run only counts."""
    now = datetime.now(UTC)
    old = [await views.create(f"Old {n}", who) for n, who in enumerate((ME, OTHER, ME))]
    recent, live = await views.create("Recent"), await views.create("Live")
    for view in old:
        view.deleted_at = now - timedelta(days=40)
    recent.deleted_at = now
    purge = PurgeExpiredViews(views.uow, views.guard)
    cutoff = now - timedelta(days=30)

    counted = await purge.handle(
        PurgeExpiredViewsCommand(older_than=cutoff, dry_run=True), SYSTEM_ACTOR
    )
    assert counted.views == 3
    done = await purge.handle(
        PurgeExpiredViewsCommand(older_than=cutoff, batch_size=2), SYSTEM_ACTOR
    )
    assert done.views == 3
    assert set(views.store._views) == {recent.id, live.id}


async def test_the_retention_purge_skips_one_restored_meanwhile(
    views: Views, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It was listed as deleted, but is live again when its turn comes."""
    view = await views.create()
    batches = [[view], []]

    async def listed(*_: object, **__: object) -> list[View]:
        return batches.pop(0)

    monkeypatch.setattr(views.store, "list_deleted_before", listed)

    done = await PurgeExpiredViews(views.uow, views.guard).handle(
        PurgeExpiredViewsCommand(older_than=datetime.now(UTC)), SYSTEM_ACTOR
    )

    assert done.views == 0
    assert view.id in views.store._views


def test_the_retention_purge_refuses_a_cutoff_it_cannot_use() -> None:
    """A naive time, or a batch that would never get anywhere."""
    with pytest.raises(ValidationError, match="timezone"):
        PurgeExpiredViewsCommand(older_than=datetime(2026, 1, 1))
    with pytest.raises(ValidationError, match="at least 1"):
        PurgeExpiredViewsCommand(older_than=datetime.now(UTC), batch_size=0)
