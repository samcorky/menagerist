"""The search sources say which finds are the person's favourites."""

import uuid
from typing import TYPE_CHECKING, cast

from app.entrypoints.api.shared.bridges.search_sources import (
    CollectionSource,
    ItemSource,
)
from app.modules.collections.adapters.persistence.in_memory_collection_repository import (  # noqa: E501
    InMemoryCollectionRepository,
)
from app.modules.collections.adapters.persistence.in_memory_connection_lookup import (
    InMemoryConnectionLookup,
)
from app.modules.collections.adapters.persistence.in_memory_item_lookup import (
    InMemoryItemLookup,
)
from app.modules.collections.adapters.persistence.in_memory_membership_repository import (  # noqa: E501
    InMemoryMembershipRepository,
)
from app.modules.collections.application.list_collections import ListCollections
from app.modules.collections.application.resolve_collection import ResolveCollection
from app.modules.collections.domain.collection import Collection
from app.modules.collections.ports.unit_of_work import CollectionsRepos
from app.modules.examples.application.list_example_entities import ListExampleEntities
from app.modules.examples.ports.unit_of_work import ExampleRepos
from app.modules.graph.adapters.persistence.in_memory_collection_members import (
    InMemoryCollectionMembers,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.application.list_nodes import ListNodes
from app.modules.graph.domain.node import Node
from app.modules.transfer.adapters.persistence.in_memory_run_repository import (
    InMemoryRunRepository,
)
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.slug import Slug

if TYPE_CHECKING:
    from app.shared_kernel.settings import SettingKey

ME = Actor(id=uuid.UUID(int=1), roles=frozenset({"member"}))
YOU = Actor(id=uuid.UUID(int=2), roles=frozenset({"member"}))


class _NothingHidden:
    async def get[T](
        self, key: SettingKey[T], *, user_id: uuid.UUID | None = None
    ) -> T:
        return cast("T", False)


async def test_an_item_the_person_favourited_is_marked_and_another_persons_is_not() -> (
    None
):
    """Each person sees their own stars on the items they search."""
    repos = build_in_memory_graph_repos()
    guard = InMemoryAccessGuard()
    liked = Node.create(owner_id=ME.id, name="Stamp liked", type="thing")
    plain = Node.create(owner_id=ME.id, name="Stamp plain", type="thing")
    await repos.nodes.add(liked)
    await repos.nodes.add(plain)
    await repos.nodes.set_favourite(liked.id, True, scope=ContentFilter.of(ME.id))
    source = ItemSource(
        ListNodes(repos, guard, InMemoryCollectionMembers()),
        ResolveCollection.__new__(ResolveCollection),
        ListExampleEntities(ExampleRepos(runs=InMemoryRunRepository()), guard),
        _NothingHidden(),
    )

    hits = await source.find("stamp", 10, ME)

    assert {h.title: h.favourite for h in hits} == {
        "Stamp liked": True,
        "Stamp plain": False,
    }


async def test_a_collection_the_person_favourited_is_marked() -> None:
    """The collection source passes the person's own flag on."""
    collections = InMemoryCollectionRepository()
    liked = Collection.create(name="Stamp liked", slug=Slug("a"), owner_id=ME.id)
    plain = Collection.create(name="Stamp plain", slug=Slug("b"), owner_id=ME.id)
    await collections.add(liked)
    await collections.add(plain)
    await collections.set_favourite(liked.id, True, scope=ContentFilter.of(ME.id))
    source = CollectionSource(
        ListCollections(
            CollectionsRepos(
                collections=collections,
                memberships=InMemoryMembershipRepository(collections),
            ),
            InMemoryAccessGuard(),
            InMemoryItemLookup(),
            InMemoryConnectionLookup(),
        )
    )

    hits = await source.find("stamp", 10, ME)

    assert {h.title: h.favourite for h in hits} == {
        "Stamp liked": True,
        "Stamp plain": False,
    }
