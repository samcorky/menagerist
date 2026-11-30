"""What every collection costs and how it nests (#757).

"In a collection" and "in no collection" name no list. Every manual collection of the
caller's is one target with no lookup, so the work does not grow with how many
collections there are; only the smart ones are read, once, and inlined.
"""

import uuid
from datetime import date
from typing import TYPE_CHECKING, Any

from app.modules.graph.adapters.persistence.in_memory_external_conditions import (
    InMemoryExternalConditions,
)
from app.modules.graph.adapters.persistence.in_memory_node_repository import (
    InMemoryNodeRepository,
)
from app.modules.graph.application.collection_expansion import MAX_NESTING
from app.modules.graph.application.prepare_query import prepare_query
from app.modules.graph.domain.query import (
    CollectionCondition,
    EveryManualTarget,
    SmartTarget,
)
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import Page

if TYPE_CHECKING:
    from app.modules.graph.ports.collection_definitions import (
        CollectionDefinition,
        SmartCollection,
    )

ALICE = uuid.UUID(int=701)
BOB = uuid.UUID(int=702)
TODAY = date(2026, 11, 30)
EVERY = {
    "v": 1,
    "where": {"op": "and", "children": [{"kind": "collection", "mode": "any"}]},
}
FAVOURITES = {
    "v": 1,
    "where": {"op": "and", "children": [{"kind": "favourite", "value": True}]},
}


class CountingProvider(InMemoryExternalConditions):
    """The in-memory collections, counting how they are asked about."""

    def __init__(self) -> None:
        super().__init__()
        self.gets = 0
        self.lists = 0

    async def get(
        self, collection_id: uuid.UUID, scope: ContentFilter
    ) -> CollectionDefinition | None:
        """Count the lookup."""
        self.gets += 1
        return await super().get(collection_id, scope)

    async def list_smart(self, scope: ContentFilter) -> list[SmartCollection]:
        """Count the listing."""
        self.lists += 1
        return await super().list_smart(scope)


class _NoTypes:
    async def list(self, *, scope: Any, page: Any) -> Page[Any]:  # noqa: ANN401
        return Page(items=[])


def _repos(provider: CountingProvider, *, lookups: bool = True) -> GraphRepos:
    return GraphRepos(
        nodes=InMemoryNodeRepository(provider),
        edges=None,  # type: ignore[arg-type]
        node_types=_NoTypes(),  # type: ignore[arg-type]
        edge_types=None,  # type: ignore[arg-type]
        external=provider,
        definitions=provider if lookups else None,
    )


async def _targets(
    provider: CountingProvider, self_id: uuid.UUID | None = None
) -> tuple[list[Any], list[str]]:
    resolved, warnings = await prepare_query(
        _repos(provider), EVERY, TODAY, scope=ContentFilter.of(ALICE), self_id=self_id
    )
    where = resolved.query.where
    assert where is not None
    condition = where.children[0]
    assert isinstance(condition, CollectionCondition)
    return list(condition.targets), [w.message for w in warnings]


async def test_the_work_does_not_grow_with_the_number_of_manual_collections() -> None:
    """Hundreds of manual collections are one target, with no lookup for any of them."""
    provider = CountingProvider()
    for n in range(500):
        provider.add_collection(uuid.UUID(int=0xA000 + n), owner_id=ALICE)

    targets, warnings = await _targets(provider)

    assert targets == [EveryManualTarget()]
    assert warnings == []
    assert provider.gets == 0
    assert provider.lists == 1


async def test_only_the_smart_collections_are_read_and_inlined() -> None:
    """Only the caller's own smart collections come with the one target."""
    provider = CountingProvider()
    mine = uuid.UUID(int=0xB001)
    provider.add_collection(mine, owner_id=ALICE, definition=FAVOURITES)
    provider.add_collection(uuid.UUID(int=0xB002), owner_id=BOB, definition=FAVOURITES)
    provider.add_collection(uuid.UUID(int=0xB003), owner_id=ALICE)

    targets, _ = await _targets(provider)

    assert targets[0] == EveryManualTarget()
    assert [t.id for t in targets[1:] if isinstance(t, SmartTarget)] == [mine]
    assert len(targets) == 2


async def test_a_smart_collection_being_saved_is_not_one_of_every_collection() -> None:
    """It cannot be a member of itself, so "in no collection" can be saved as smart."""
    provider = CountingProvider()
    saving = uuid.UUID(int=0xC001)
    provider.add_collection(saving, owner_id=ALICE, definition=EVERY)

    targets, _ = await _targets(provider, self_id=saving)

    assert targets == [EveryManualTarget()]


async def test_collections_that_each_ask_for_every_collection_stop_nesting() -> None:
    """Smart collections made of every collection are followed, then given up on."""
    provider = CountingProvider()
    for n in range(MAX_NESTING + 1):
        provider.add_collection(
            uuid.UUID(int=0xD000 + n), owner_id=ALICE, definition=EVERY
        )

    _, warnings = await _targets(provider)

    assert warnings
    assert set(warnings) == {"Collections are nested too deeply."}


async def test_without_definitions_every_collection_is_nothing() -> None:
    """A search that cannot look collections up has no targets."""
    provider = CountingProvider()
    repos = _repos(provider, lookups=False)
    resolved, _ = await prepare_query(
        repos, EVERY, TODAY, scope=ContentFilter.of(ALICE)
    )

    assert resolved.query.where is not None
    condition = resolved.query.where.children[0]
    assert isinstance(condition, CollectionCondition)
    assert condition.targets == ()
