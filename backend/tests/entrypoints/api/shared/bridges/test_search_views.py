"""Saved views in the search over everything."""

import uuid

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.search_sources import ViewSource
from app.modules.search.domain.search_hit import SearchKind
from app.modules.views.adapters.persistence.in_memory_view_repository import (
    InMemoryViewRepository,
)
from app.modules.views.application.list_views import ListViews
from app.modules.views.domain.view import View, ViewKind
from app.modules.views.ports.unit_of_work import ViewsRepos
from app.shared_kernel.actor import Actor
from app.shared_kernel.slug import Slug

ME = Actor(id=uuid.uuid7(), roles=frozenset({"member"}))


async def test_a_persons_own_views_are_found_by_name() -> None:
    """With what opens them: the slug, and which page of Explore it is."""
    views = InMemoryViewRepository()
    for name, owner in (("Near London", ME.id), ("London too", uuid.uuid7())):
        await views.add(
            View.create(
                name=name,
                slug=Slug(name),
                owner_id=owner,
                kind=ViewKind.MAP,
                setup={},
            )
        )
    source = ViewSource(ListViews(ViewsRepos(views=views), get_access_guard()))

    [hit] = await source.find("london", 5, ME)

    assert (hit.kind, hit.title, hit.slug, hit.group) == (
        SearchKind.VIEW,
        "Near London",
        "near-london",
        "map",
    )
    assert await source.find("paris", 5, ME) == []
    # Every match, for the search to rank: the best one may be the newest.
    for n in range(3):
        await views.add(
            View.create(
                name=f"London {n}",
                slug=Slug(f"london-{n}"),
                owner_id=ME.id,
                kind=ViewKind.MAP,
                setup={},
            )
        )
    assert len(await source.find("london", 1, ME)) == 4
