"""Finding the records that may be an item, by its name, for a person to judge."""

import uuid
from dataclasses import replace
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
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.find_possible_matches import (
    FindPossibleMatches,
    FindPossibleMatchesQuery,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.modules.enrichment.domain.rejected_match import RejectedMatch
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    from app.modules.enrichment.domain.provider import Candidate

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
FILM = TypeRef(id=uuid.uuid4(), slug="film", parent_id=None, field_keys=frozenset())
UNTYPED, ITEM = uuid.uuid4(), uuid.uuid4()


class _World:
    def __init__(self, *providers: InMemoryEnrichmentProvider) -> None:
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
        )
        item_types = InMemoryItemTypes()
        item_types.add_type(ALICE.id, FILM)
        item_types.add_item(ALICE.id, ITEM, ItemType(type=FILM))
        item_types.add_item(ALICE.id, UNTYPED, ItemType(type=None))
        self.find = FindPossibleMatches(
            self.repos,
            InMemoryAccessGuard(),
            ProviderRegistry(list(providers)),
            InMemoryProviderSettings([p.info.key for p in providers]),
            item_types,
        )

    async def use(self, *sources: tuple[str, str]) -> None:
        await self.repos.type_sources.replace_for_type(
            FILM.id,
            [TypeSource.create(ALICE.id, FILM.id, p, k, {}) for p, k in sources],
            owner_id=ALICE.id,
        )

    async def ask(self, text: str = "matrix", item: uuid.UUID = ITEM) -> list:  # type: ignore[type-arg]
        return await self.find.handle(
            FindPossibleMatchesQuery(item_id=item, text=text), ALICE
        )


def test_it_reads_a_source() -> None:
    """Asking only reads."""
    assert FindPossibleMatches.access == Content(EnrichmentPermission.SOURCE_READ)


async def test_records_of_the_name_are_offered_and_nothing_is_linked(
    films: InMemoryEnrichmentProvider,
) -> None:
    """The person judges them."""
    world = _World(films)
    await world.use(("films", "movie"))

    (group,) = await world.ask()

    assert group.provider == "films"
    assert {r.candidate.external_id for r in group.records} == {"m1", "m2"}
    assert (
        await world.repos.links.list_for_item(
            ITEM, scope=InMemoryAccessGuard().scope_for(ALICE)
        )
        == []
    )


async def test_a_ruled_out_record_is_left_out(
    films: InMemoryEnrichmentProvider,
) -> None:
    """It is not offered for the item again."""
    world = _World(films)
    await world.use(("films", "movie"))
    await world.repos.rejections.add(
        RejectedMatch.create(ALICE.id, ITEM, "films", "movie", "m2", "Reloaded")
    )

    (group,) = await world.ask()

    assert [r.candidate.external_id for r in group.records] == ["m1"]


async def test_a_record_stating_a_different_id_is_left_out(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The item's matches say it is another record."""
    world = _World(films, books)
    await world.use(("films", "movie"))
    link = EnrichmentLink.create(ALICE.id, ITEM, "books", "book", "b1", {})
    link.know(["imdb:tt1"])
    await world.repos.links.add(link)
    films.identifiers.update({"m1": ("imdb:tt1",), "m2": ("imdb:tt2",)})

    (group,) = await world.ask()

    assert [r.candidate.external_id for r in group.records] == ["m1"]


async def test_a_source_the_item_is_matched_at_is_not_asked(
    films: InMemoryEnrichmentProvider,
) -> None:
    """There is nothing to judge there."""
    world = _World(films)
    await world.use(("films", "movie"))
    await world.repos.links.add(
        EnrichmentLink.create(ALICE.id, ITEM, "films", "movie", "m1", {})
    )

    assert await world.ask() == []
    assert films.calls == 0


async def test_a_source_with_nothing_to_judge_is_left_out(
    films: InMemoryEnrichmentProvider,
) -> None:
    """No group, rather than an empty one."""
    world = _World(films)
    await world.use(("films", "movie"))

    assert await world.ask("zzz") == []


class _Failing:
    """Wraps a provider so its search fails."""

    def __init__(self, inner: InMemoryEnrichmentProvider, error: Exception) -> None:
        self._inner = inner
        self._error = error
        self.info = inner.info

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        raise self._error

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)


@pytest.mark.parametrize(
    "error", [ProviderUnavailableError("down"), ProviderBusyError("slow")]
)
async def test_a_source_that_cannot_be_asked_gives_its_failure(
    films: InMemoryEnrichmentProvider, error: Exception
) -> None:
    """The person is told rather than shown nothing."""
    world = _World(_Failing(films, error))  # type: ignore[arg-type]
    await world.use(("films", "movie"))

    (group,) = await world.ask()

    assert group.failure == str(error)
    assert group.records == ()


async def test_blank_text_is_refused(films: InMemoryEnrichmentProvider) -> None:
    """There is nothing to search for."""
    world = _World(films)

    with pytest.raises(ValidationError):
        await world.ask("  ")


async def test_an_untyped_item_has_nothing_to_judge(
    films: InMemoryEnrichmentProvider,
) -> None:
    """With no type there are no sources."""
    world = _World(films)

    assert await world.ask(item=UNTYPED) == []


async def test_an_item_that_cannot_be_seen_is_not_found(
    films: InMemoryEnrichmentProvider,
) -> None:
    """Another person's item is as good as missing."""
    world = _World(films)

    with pytest.raises(ItemNotFoundError):
        await world.find.handle(
            FindPossibleMatchesQuery(item_id=ITEM, text="matrix"), BOB
        )


class _Silent:
    """A source whose search leaves out ids that its records state."""

    def __init__(self, inner: InMemoryEnrichmentProvider) -> None:
        self._inner = inner
        self.info = inner.info

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        found = await self._inner.search(kind, text, limit=limit, offset=offset)
        return [replace(candidate, identifiers=()) for candidate in found]

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)


async def test_the_ids_a_search_left_out_are_read_to_rule_a_record_out(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A record whose own page states a different id is not offered."""
    world = _World(_Silent(films), books)  # type: ignore[arg-type]
    await world.use(("films", "movie"))
    link = EnrichmentLink.create(ALICE.id, ITEM, "books", "book", "b1", {})
    link.know(["imdb:tt1"])
    await world.repos.links.add(link)
    films.identifiers.update({"m1": ("imdb:tt1",), "m2": ("imdb:tt2",)})

    (group,) = await world.ask()

    assert [r.candidate.external_id for r in group.records] == ["m1"]
    assert group.records[0].candidate.identifiers == ("imdb:tt1",)


async def test_a_record_another_source_backs_says_so_and_comes_first(
    films: InMemoryEnrichmentProvider,
) -> None:
    """Its record states the IMDb id a record at Wikidata states too (#1782)."""
    wiki = InMemoryEnrichmentProvider(
        ProviderInfo(
            key="wiki",
            label="Wikidata",
            kinds=(RecordKind(key="movie", label="Films"),),
        ),
        {"movie": {"q1": ("The Matrix", {"year": 1999})}},
    )
    films.identifiers.update({"m2": ("imdb:tt0234215",)})
    wiki.identifiers.update({"q1": ("imdb:tt0234215",)})
    world = _World(films, wiki)
    await world.use(("films", "movie"), ("wiki", "movie"))

    film_group, wiki_group = await world.ask()

    assert [r.candidate.external_id for r in film_group.records] == ["m2", "m1"]
    assert [r.agrees for r in film_group.records] == [
        "Wikidata agrees: IMDb tt0234215",
        "",
    ]
    assert wiki_group.records[0].agrees == "Film database agrees: IMDb tt0234215"


class _Bare(InMemoryEnrichmentProvider):
    """A source whose search states only its own id, as TMDB's does."""

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        found = await super().search(kind, text, limit=limit, offset=offset)
        return [
            replace(c, identifiers=(f"{self.info.key}:{c.external_id}",)) for c in found
        ]


async def test_records_are_read_for_their_ids_when_the_item_has_none_yet() -> None:
    """The searches state only each source's own id; the records state the IMDb one."""
    films = _Bare(
        ProviderInfo(
            key="films", label="TMDB", kinds=(RecordKind(key="movie", label="Films"),)
        ),
        {"movie": {"m1": ("The Matrix", {})}},
    )
    wiki = _Bare(
        ProviderInfo(
            key="wiki",
            label="Wikidata",
            kinds=(RecordKind(key="movie", label="Films"),),
        ),
        {"movie": {"q1": ("The Matrix", {})}},
    )
    films.identifiers.update({"m1": ("imdb:tt0133093",)})
    wiki.identifiers.update({"q1": ("imdb:tt0133093",)})
    world = _World(films, wiki)
    await world.use(("films", "movie"), ("wiki", "movie"))

    film_group, wiki_group = await world.ask()

    assert film_group.records[0].agrees == "Wikidata agrees: IMDb tt0133093"
    assert wiki_group.records[0].agrees == "TMDB agrees: IMDb tt0133093"
    assert film_group.records[0].candidate.identifiers == (
        "films:m1",
        "imdb:tt0133093",
    )


async def test_one_source_alone_is_not_read_whole(
    films: InMemoryEnrichmentProvider,
) -> None:
    """With nothing to back its records, only the search is asked."""
    world = _World(films)
    await world.use(("films", "movie"))

    await world.ask()

    assert films.calls == 1
