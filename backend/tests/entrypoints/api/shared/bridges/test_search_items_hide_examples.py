"""The item search leaves a person's example items out when they ask it to."""

import uuid
from typing import TYPE_CHECKING, cast

from app.entrypoints.api.shared.bridges.search_sources import ItemSource
from app.modules.collections.application.resolve_collection import ResolveCollection
from app.modules.examples.application.list_example_entities import (
    ExampleEntities,
    ListExampleEntities,
    ListExampleEntitiesQuery,
)
from app.modules.examples.ports.unit_of_work import ExampleRepos
from app.modules.graph.adapters.persistence.in_memory_collection_members import (
    InMemoryCollectionMembers,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.application.list_nodes import ListNodes
from app.modules.graph.domain.node import Node
from app.modules.search.application.setting_keys import HIDE_EXAMPLES
from app.modules.transfer.adapters.persistence.in_memory_run_repository import (
    InMemoryRunRepository,
)
from app.modules.transfer.domain.entity_kind import EntityKind
from app.modules.transfer.domain.run import Run
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ForbiddenError

if TYPE_CHECKING:
    from app.shared_kernel.settings import SettingKey

ME = Actor(id=uuid.UUID(int=1), roles=frozenset({"member"}))
YOU = Actor(id=uuid.UUID(int=2), roles=frozenset({"member"}))


class _Switches:
    """Each person's switch, off unless named in `on`."""

    def __init__(self, *on: Actor) -> None:
        self.on = {a.id for a in on}

    async def get[T](
        self, key: SettingKey[T], *, user_id: uuid.UUID | None = None
    ) -> T:
        assert key == HIDE_EXAMPLES
        return cast("T", user_id in self.on)


class _NoExamplesForYou(ListExampleEntities):
    """Example packs this person may not read."""

    async def _handle(
        self, query: ListExampleEntitiesQuery, actor: Actor
    ) -> ExampleEntities:
        raise ForbiddenError("no")


async def _source(
    switches: _Switches, *, forbidden: bool = False
) -> tuple[ItemSource, dict[str, uuid.UUID]]:
    """Two examples and two of my own, all saying "stamp"; the examples come first."""
    repos = build_in_memory_graph_repos()
    guard = InMemoryAccessGuard()
    ids: dict[str, uuid.UUID] = {}
    for name in ("Stamp example 1", "Stamp example 2", "Stamp mine 1", "Stamp mine 2"):
        node = Node.create(owner_id=ME.id, name=name, type="thing")
        await repos.nodes.add(node)
        ids[name] = node.id
    runs = InMemoryRunRepository()
    installation = Run.start("pack", ME.id)
    for name in ("Stamp example 1", "Stamp example 2"):
        installation.record(EntityKind.ITEM, name, name, ids[name], "hash")
    installation.mark_installed()
    await runs.add(installation)
    examples_type = _NoExamplesForYou if forbidden else ListExampleEntities
    source = ItemSource(
        ListNodes(repos, guard, InMemoryCollectionMembers()),
        ResolveCollection.__new__(ResolveCollection),
        examples_type(ExampleRepos(runs=runs), guard),
        switches,
    )
    return source, ids


async def test_examples_show_while_the_switch_is_off() -> None:
    """Nothing is hidden unless asked for."""
    source, _ = await _source(_Switches())

    hits = await source.find("stamp", 10, ME)

    assert len(hits) == 4


async def test_examples_are_left_out_and_the_limit_is_spent_on_real_matches() -> None:
    """A limit of two gives my two, not the examples that would have ranked first."""
    source, _ = await _source(_Switches(ME))

    hits = await source.find("stamp", 2, ME)

    assert {h.title for h in hits} == {"Stamp mine 1", "Stamp mine 2"}


async def test_a_word_only_an_example_has_finds_nothing() -> None:
    """With the switch on, an example is not found by its own name."""
    source, _ = await _source(_Switches(ME))

    assert await source.find("example", 10, ME) == []


async def test_someone_elses_switch_does_not_change_my_results() -> None:
    """The switch belongs to the person who set it."""
    source, _ = await _source(_Switches(YOU))

    hits = await source.find("stamp", 10, ME)

    assert len(hits) == 4


async def test_someone_who_may_not_read_example_packs_still_finds_their_items() -> None:
    """No example packs to read means nothing to hide, not a search with no items."""
    source, _ = await _source(_Switches(ME), forbidden=True)

    hits = await source.find("stamp", 10, ME)

    assert len(hits) == 4
