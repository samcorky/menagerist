"""An item found by text on a connection says which connection held it."""

import uuid
from typing import TYPE_CHECKING, cast

from app.entrypoints.api.shared.bridges.search_sources import ItemSource
from app.modules.collections.application.resolve_collection import ResolveCollection
from app.modules.examples.application.list_example_entities import ListExampleEntities
from app.modules.examples.ports.unit_of_work import ExampleRepos
from app.modules.graph.adapters.persistence.in_memory_collection_members import (
    InMemoryCollectionMembers,
)
from app.modules.graph.adapters.persistence.in_memory_external_conditions import (
    InMemoryExternalConditions,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.application.list_nodes import ListNodes
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.node import Node
from app.modules.transfer.adapters.persistence.in_memory_run_repository import (
    InMemoryRunRepository,
)
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from app.shared_kernel.settings import SettingKey

OWNER = uuid.UUID(int=1)
ACTOR = Actor(id=OWNER, roles=frozenset({"member"}))


class _NothingHidden:
    """A settings reader whose people have asked for nothing to be hidden."""

    async def get[T](
        self, key: SettingKey[T], *, user_id: uuid.UUID | None = None
    ) -> T:
        del key, user_id
        return cast("T", False)


async def _source(poster_note: dict[str, object]) -> ItemSource:
    provider = InMemoryExternalConditions()
    repos = build_in_memory_graph_repos(external=provider, definitions=provider)
    guard = InMemoryAccessGuard()
    ids = {}
    for name in ("Poster", "Corner shop"):
        node = Node.create(owner_id=OWNER, name=name, type="thing")
        await repos.nodes.add(node)
        ids[name] = node.id
    await repos.edges.add(
        Edge.create(
            owner_id=OWNER,
            source_id=ids["Poster"],
            target_id=ids["Corner shop"],
            type="bought-from",
            attributes=poster_note,
        )
    )
    return ItemSource(
        ListNodes(repos, guard, InMemoryCollectionMembers()),
        ResolveCollection.__new__(ResolveCollection),
        ListExampleEntities(ExampleRepos(runs=InMemoryRunRepository()), guard),
        _NothingHidden(),
    )


async def test_both_ends_say_which_connection_held_the_text() -> None:
    """The poster names the shop, and the shop names the poster."""
    source = await _source({"note": "Signed copy", "price": 12})

    hits = await source.find("signed", 10, ACTOR)

    assert {h.title: (h.via_item, h.via_text) for h in hits} == {
        "Poster": ("Corner shop", "Signed copy"),
        "Corner shop": ("Poster", "Signed copy"),
    }


async def test_a_number_on_a_connection_is_found_as_text() -> None:
    """A price is read as the digits it shows."""
    source = await _source({"price": 12})

    hits = await source.find("12", 10, ACTOR)

    assert {h.via_text for h in hits} == {"12"}


async def test_an_item_whose_own_name_matches_is_not_explained_by_a_connection() -> (
    None
):
    """The name is reason enough; the other end still is the connection's match."""
    source = await _source({"note": "poster sale"})

    hits = {h.title: h for h in await source.find("poster", 10, ACTOR)}

    assert hits["Poster"].via_item is None
    assert (hits["Corner shop"].via_item, hits["Corner shop"].via_text) == (
        "Poster",
        "poster sale",
    )


async def test_an_item_with_no_connection_text_has_no_reason_given() -> None:
    """A search that matches nothing on a connection adds nothing."""
    source = await _source({"note": "plain"})

    assert await source.find("zzz", 10, ACTOR) == []
