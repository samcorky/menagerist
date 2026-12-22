"""Looking for records across the sources a person's item types use."""

import asyncio
import uuid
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
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.look_up_records import (
    MAX_ASKED_TOGETHER,
    MAX_KINDS,
    MAX_TEXT_LENGTH,
    RESULTS_PER_KIND,
    KindToAsk,
    LookupGroup,
    LookUpRecords,
    LookUpRecordsQuery,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    from app.modules.enrichment.domain.provider import Candidate

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
FILM, DOCUMENTARY, ACTOR, BOOK = (uuid.uuid4() for _ in range(4))
ITEM = uuid.uuid4()


class _World:
    """The lookup over in-memory adapters, with Alice's types set up for sources."""

    def __init__(
        self,
        providers: list[InMemoryEnrichmentProvider],
        *,
        enabled: list[str],
    ) -> None:
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
        )
        self.lookup = LookUpRecords(
            self.repos,
            InMemoryAccessGuard(),
            ProviderRegistry(providers),
            InMemoryProviderSettings(enabled),
        )

    async def use(
        self,
        type_id: uuid.UUID,
        *sources: tuple[str, str],
        owner: Actor = ALICE,
    ) -> None:
        """Set a type up for these sources, in this order."""
        await self.repos.type_sources.replace_for_type(
            type_id,
            [
                TypeSource.create(owner.id, type_id, provider, kind, {}, position=place)
                for place, (provider, kind) in enumerate(sources)
            ],
            owner_id=owner.id,
        )

    async def ask(
        self,
        text: str,
        actor: Actor = ALICE,
        kinds: tuple[KindToAsk, ...] | None = None,
    ) -> list[LookupGroup]:
        """Look `text` up as `actor`, in the kinds named or the ones the types use."""
        return await self.lookup.handle(
            LookUpRecordsQuery(text=text, kinds=kinds), actor
        )


def test_looking_up_needs_permission_to_read_sources() -> None:
    """It reads outside records and the person's own links, and changes nothing."""
    assert LookUpRecords.access == Content(EnrichmentPermission.SOURCE_READ)


async def test_each_source_and_kind_the_types_use_is_asked_once(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Two film types and an actor type make a movies group and a people group."""
    world = _World([films, books], enabled=["films", "books"])
    await world.use(FILM, ("films", "movie"))
    await world.use(DOCUMENTARY, ("films", "movie"))
    await world.use(ACTOR, ("films", "person"))
    await world.use(BOOK, ("books", "book"))

    groups = await world.ask("matrix")

    assert sorted((g.provider, g.kind) for g in groups) == [
        ("books", "book"),
        ("films", "movie"),
        ("films", "person"),
    ]
    movies = next(g for g in groups if g.kind == "movie")
    assert set(movies.type_ids) == {FILM, DOCUMENTARY}
    assert [r.candidate.title for r in movies.records] == [
        "The Matrix",
        "The Matrix Reloaded",
    ]
    assert (movies.provider_label, movies.kind_label) == ("Film database", "Movies")


async def test_a_kind_no_type_uses_is_never_asked(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """With only movies in use, the source is asked once, and for movies."""
    world = _World([films, books], enabled=["films", "books"])
    await world.use(FILM, ("films", "movie"))

    groups = await world.ask("matrix")

    assert [(g.provider, g.kind) for g in groups] == [("films", "movie")]
    assert films.calls == 1
    assert books.calls == 0


async def test_a_source_that_is_off_is_not_asked(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Nothing contacts a source an administrator has not turned on."""
    world = _World([films, books], enabled=["books"])
    await world.use(FILM, ("films", "movie"))
    await world.use(BOOK, ("books", "book"))

    groups = await world.ask("dune")

    assert [g.provider for g in groups] == ["books"]
    assert films.calls == 0


async def test_a_source_a_type_names_but_this_server_no_longer_has_is_skipped(
    films: InMemoryEnrichmentProvider,
) -> None:
    """A type set up for a source that has gone is left out, not an error."""
    world = _World([films], enabled=["films"])
    await world.use(FILM, ("films", "movie"), ("gone", "thing"))

    groups = await world.ask("matrix")

    assert [g.provider for g in groups] == ["films"]


async def test_another_persons_types_are_not_used(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Bob chose a source for his type: that gives Alice nothing to look up."""
    world = _World([films, books], enabled=["films", "books"])
    await world.use(FILM, ("films", "movie"), owner=BOB)

    assert await world.ask("matrix", ALICE) == []
    assert films.calls == 0


async def test_a_record_already_matched_to_an_item_says_which(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The items matched to a record come with it, so the person can open one."""
    world = _World([films, books], enabled=["films"])
    await world.use(FILM, ("films", "movie"))
    await world.repos.links.add(
        EnrichmentLink.create(ALICE.id, ITEM, "films", "movie", "m1", {})
    )

    [group] = await world.ask("matrix")

    by_id = {r.candidate.external_id: r.item_ids for r in group.records}
    assert by_id == {"m1": (ITEM,), "m2": ()}


async def test_a_record_matched_at_another_source_says_which_item(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A shared id (here an ISBN) recognises an item matched through another source."""
    films.identifiers = {"m1": ("isbn:9780441172719",)}
    world = _World([films, books], enabled=["films"])
    await world.use(FILM, ("films", "movie"))
    elsewhere = EnrichmentLink.create(ALICE.id, ITEM, "books", "book", "b9", {})
    elsewhere.know(["isbn:9780441172719"])
    await world.repos.links.add(elsewhere)
    theirs = EnrichmentLink.create(BOB.id, uuid.uuid4(), "books", "book", "b9", {})
    theirs.know(["isbn:9780441172719"])
    await world.repos.links.add(theirs)

    [group] = await world.ask("matrix")

    by_id = {r.candidate.external_id: r.item_ids for r in group.records}
    assert by_id == {"m1": (ITEM,), "m2": ()}


async def test_an_item_of_another_person_matched_to_the_record_is_not_shown(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Only Alice's own items are offered to Alice."""
    world = _World([films, books], enabled=["films"])
    await world.use(FILM, ("films", "movie"))
    await world.repos.links.add(
        EnrichmentLink.create(BOB.id, uuid.uuid4(), "films", "movie", "m1", {})
    )

    [group] = await world.ask("matrix")

    assert all(r.item_ids == () for r in group.records)


class _Failing(InMemoryEnrichmentProvider):
    """A source that cannot be asked."""

    def __init__(self, error: Exception) -> None:
        super().__init__(
            ProviderInfo(
                key="down",
                label="Down",
                kinds=(RecordKind(key="thing", label="Things"),),
            ),
            {},
        )
        self._error = error

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        """Fail the way an unreachable source does."""
        raise self._error


@pytest.mark.parametrize(
    "error",
    [
        ProviderUnavailableError("Down could not be reached."),
        ProviderBusyError("Busy."),
    ],
)
async def test_a_source_that_cannot_be_asked_is_reported_and_the_rest_answer(
    films: InMemoryEnrichmentProvider, error: Exception
) -> None:
    """One source being down does not fail the lookup."""
    world = _World([films, _Failing(error)], enabled=["films", "down"])
    await world.use(FILM, ("films", "movie"), ("down", "thing"))

    groups = await world.ask("matrix")

    down = next(g for g in groups if g.provider == "down")
    assert (down.records, down.failure) == ((), str(error))
    movies = next(g for g in groups if g.provider == "films")
    assert movies.failure is None
    assert len(movies.records) == 2


async def test_blank_text_asks_nothing_and_long_text_is_cut(
    films: InMemoryEnrichmentProvider,
) -> None:
    """Blank is refused before any source is asked; a paste is cut to the limit."""
    world = _World([films], enabled=["films"])
    await world.use(FILM, ("films", "movie"))

    with pytest.raises(ValidationError):
        await world.ask("   ")
    assert films.calls == 0

    await world.ask("x" * (MAX_TEXT_LENGTH + 100))
    assert films.calls == 1


async def test_only_the_best_few_of_each_kind_are_returned() -> None:
    """A lookup is for finding the one record, so each kind is cut short."""
    info = ProviderInfo(
        key="many", label="Many", kinds=(RecordKind(key="thing", label="Things"),)
    )
    many = InMemoryEnrichmentProvider(
        info,
        {"thing": {str(n): (f"Thing {n}", {}) for n in range(RESULTS_PER_KIND + 4)}},
    )
    world = _World([many], enabled=["many"])
    await world.use(FILM, ("many", "thing"))

    [group] = await world.ask("thing")

    assert len(group.records) == RESULTS_PER_KIND
    assert group.has_more is True


async def test_a_group_with_no_more_than_it_shows_says_so(
    films: InMemoryEnrichmentProvider,
) -> None:
    """Asking one record more than is shown tells the end from a full group."""
    world = _World([films], enabled=["films"])
    await world.use(FILM, ("films", "movie"))

    [group] = await world.ask("matrix")

    assert group.has_more is False


async def test_a_person_with_no_sources_set_up_gets_nothing(
    films: InMemoryEnrichmentProvider,
) -> None:
    """With no type using a source there is nothing to look up."""
    world = _World([films], enabled=["films"])

    assert await world.ask("matrix") == []


async def test_a_kind_no_type_uses_is_asked_when_it_is_named(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The people at a source can be looked at with no type for them."""
    world = _World([films, books], enabled=["films", "books"])
    await world.use(FILM, ("films", "movie"))

    groups = await world.ask(
        "keanu",
        kinds=(KindToAsk(provider="films", kind="person"),),
    )

    [people] = groups
    assert (people.provider, people.kind, people.type_ids) == ("films", "person", ())
    assert [r.candidate.title for r in people.records] == ["Keanu Reeves"]


async def test_naming_kinds_asks_only_those_and_still_says_which_types_take_them(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A named kind that a type uses says which type; others are not asked."""
    world = _World([films, books], enabled=["films", "books"])
    await world.use(FILM, ("films", "movie"))
    await world.use(BOOK, ("books", "book"))

    groups = await world.ask(
        "matrix", kinds=(KindToAsk(provider="films", kind="movie"),)
    )

    [movies] = groups
    assert movies.type_ids == (FILM,)
    assert books.calls == 0


async def test_a_named_kind_that_is_not_a_turned_on_sources_is_left_out(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A source that is off or unknown, and a kind it does not search, are skipped."""
    world = _World([films, books], enabled=["films"])

    groups = await world.ask(
        "matrix",
        kinds=(
            KindToAsk(provider="books", kind="book"),
            KindToAsk(provider="gone", kind="thing"),
            KindToAsk(provider="films", kind="album"),
            KindToAsk(provider="films", kind="movie"),
        ),
    )

    assert [(g.provider, g.kind) for g in groups] == [("films", "movie")]
    assert books.calls == 0


async def test_naming_the_same_kind_twice_asks_it_once(
    films: InMemoryEnrichmentProvider,
) -> None:
    """A repeated name is one request."""
    world = _World([films], enabled=["films"])
    movie = KindToAsk(provider="films", kind="movie")

    groups = await world.ask("matrix", kinds=(movie, movie))

    assert len(groups) == 1
    assert films.calls == 1


async def test_naming_no_kinds_asks_nothing(films: InMemoryEnrichmentProvider) -> None:
    """An empty list is a choice of none, not a fall back to the types' kinds."""
    world = _World([films], enabled=["films"])
    await world.use(FILM, ("films", "movie"))

    assert await world.ask("matrix", kinds=()) == []
    assert films.calls == 0


async def test_too_many_kinds_are_refused_before_any_source_is_asked(
    films: InMemoryEnrichmentProvider,
) -> None:
    """Each kind is a request to an outside service, so a lookup names few."""
    world = _World([films], enabled=["films"])
    many = tuple(
        KindToAsk(provider="films", kind=f"k{n}") for n in range(MAX_KINDS + 1)
    )

    with pytest.raises(ValidationError):
        await world.ask("matrix", kinds=many)
    assert films.calls == 0


class _Counting(InMemoryEnrichmentProvider):
    """A source with many kinds that notes how many are being asked at once."""

    def __init__(self, kinds: int) -> None:
        super().__init__(
            ProviderInfo(
                key="many",
                label="Many",
                kinds=tuple(
                    RecordKind(key=f"k{i}", label=f"K{i}") for i in range(kinds)
                ),
            ),
            {},
        )
        self.asking = 0
        self.most = 0

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        """Stay a moment, so overlapping asks can be seen."""
        self.asking += 1
        self.most = max(self.most, self.asking)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        self.asking -= 1
        return []


async def test_a_lookup_asks_only_a_few_sources_at_once() -> None:
    """Every kind is asked, never more than the limit together, to spare the pool."""
    many = _Counting(MAX_ASKED_TOGETHER * 3)
    world = _World([many], enabled=["many"])
    # A type has one source for each source, so each kind is a type of its own.
    for i in range(MAX_ASKED_TOGETHER * 3):
        await world.use(uuid.uuid4(), ("many", f"k{i}"))

    groups = await world.ask("matrix")

    assert len(groups) == MAX_ASKED_TOGETHER * 3
    assert many.most == MAX_ASKED_TOGETHER
