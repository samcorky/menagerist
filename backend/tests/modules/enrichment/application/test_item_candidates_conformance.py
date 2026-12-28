"""The cases every screen that finds a record to link an item to must agree on.

The item page's possible matches (`FindPossibleMatches`) and the search in the find
and link dialogs (`ListSourceRecords` for an item) both decide what to offer with
`ItemCandidates`.
Each case runs against both, so they cannot drift apart again.
"""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from app.modules.enrichment.adapters.persistence.in_memory_collection_finding_repository import (  # noqa: E501
    InMemoryCollectionFindingRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_link_repository import (  # noqa: E501
    InMemoryEnrichmentLinkRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_run_repository import (  # noqa: E501
    InMemoryEnrichmentRunRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_rejected_match_repository import (  # noqa: E501
    InMemoryRejectedMatchRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_type_source_repository import (  # noqa: E501
    InMemoryTypeSourceRepository,
)
from app.modules.enrichment.adapters.platform.in_memory_item_types import (
    InMemoryItemTypes,
)
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.application.find_possible_matches import (
    FindPossibleMatches,
    FindPossibleMatchesQuery,
)
from app.modules.enrichment.application.list_source_records import (
    ListSourceRecords,
    ListSourceRecordsQuery,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.rejected_match import RejectedMatch
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.modules.enrichment.adapters.providers.in_memory_provider import (
        InMemoryEnrichmentProvider,
    )

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
FILM = TypeRef(id=uuid.uuid4(), slug="film", parent_id=None, field_keys=frozenset())
ITEM, OTHER = uuid.uuid4(), uuid.uuid4()


class _World:
    def __init__(
        self, films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
    ) -> None:
        self.films = films
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
        )
        item_types = InMemoryItemTypes()
        item_types.add_type(ALICE.id, FILM)
        for item in (ITEM, OTHER):
            item_types.add_item(ALICE.id, item, ItemType(type=FILM))
        parts = (
            self.repos,
            InMemoryAccessGuard(),
            ProviderRegistry([films, books]),
            InMemoryProviderSettings(["films", "books"]),
            item_types,
        )
        self.find = FindPossibleMatches(*parts)
        self.search = ListSourceRecords(*parts)

    async def use_films(self) -> None:
        await self.repos.type_sources.replace_for_type(
            FILM.id,
            [TypeSource.create(ALICE.id, FILM.id, "films", "movie", {})],
            owner_id=ALICE.id,
        )


@dataclass(frozen=True, kw_only=True)
class _Offered:
    """What a screen offers at the films source: each record and its other items."""

    other_items: dict[str, int]


async def _item_page(world: _World) -> _Offered:
    groups = await world.find.handle(
        FindPossibleMatchesQuery(item_id=ITEM, text="matrix"), ALICE
    )
    records = [r for g in groups if g.provider == "films" for r in g.records]
    return _Offered(
        other_items={
            r.candidate.external_id: len([i for i in r.item_ids if i != ITEM])
            for r in records
        }
    )


async def _dialog_search(world: _World) -> _Offered:
    page = await world.search.handle(
        ListSourceRecordsQuery(
            item_id=ITEM, provider="films", kind="movie", text="matrix"
        ),
        ALICE,
    )
    return _Offered(
        other_items={
            r.candidate.external_id: len([i for i in r.item_ids if i != ITEM])
            for r in page.items
        }
    )


SCREENS: dict[str, Callable[[_World], Awaitable[_Offered]]] = {
    "item page": _item_page,
    "find and link dialogs": _dialog_search,
}


@pytest.fixture(params=list(SCREENS))
def screen(request: pytest.FixtureRequest) -> Callable[[_World], Awaitable[_Offered]]:
    """Each screen in turn."""
    return SCREENS[request.param]


@pytest.fixture
async def world(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> _World:
    """Films set up for the film type; books there to hold another link."""
    world = _World(films, books)
    await world.use_films()
    return world


async def test_the_records_found_are_offered(
    world: _World, screen: Callable[[_World], Awaitable[_Offered]]
) -> None:
    """With nothing to rule them out, each is offered, on none of the other items."""
    assert (await screen(world)).other_items == {"m1": 0, "m2": 0}


async def test_a_record_ruled_out_for_the_item_is_not_offered(
    world: _World, screen: Callable[[_World], Awaitable[_Offered]]
) -> None:
    """Not a match, said once, holds on every screen."""
    await world.repos.rejections.add(
        RejectedMatch.create(ALICE.id, ITEM, "films", "movie", "m2", "Reloaded")
    )

    assert list((await screen(world)).other_items) == ["m1"]


async def test_a_record_whose_id_contradicts_the_items_links_is_not_offered(
    world: _World, screen: Callable[[_World], Awaitable[_Offered]]
) -> None:
    """The item's link at another source says which film it is."""
    link = EnrichmentLink.create(ALICE.id, ITEM, "books", "book", "b1", {})
    link.know(["imdb:tt1"])
    await world.repos.links.add(link)
    world.films.identifiers.update({"m1": ("imdb:tt1",), "m2": ("imdb:tt2",)})

    assert list((await screen(world)).other_items) == ["m1"]


async def test_a_record_another_item_is_linked_to_says_so(
    world: _World, screen: Callable[[_World], Awaitable[_Offered]]
) -> None:
    """A second copy is fine, a duplicate worth a flag: both screens say so."""
    await world.repos.links.add(
        EnrichmentLink.create(ALICE.id, OTHER, "films", "movie", "m1", {})
    )

    assert (await screen(world)).other_items == {"m1": 1, "m2": 0}
