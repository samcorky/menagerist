"""Linking one item on its own wherever a shared id leaves no doubt."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import NoReturn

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
from app.modules.enrichment.adapters.persistence.in_memory_link_history import (
    InMemoryLinkHistory,
)
from app.modules.enrichment.adapters.persistence.in_memory_rejected_match_repository import (  # noqa: E501
    InMemoryRejectedMatchRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_type_source_repository import (  # noqa: E501
    InMemoryTypeSourceRepository,
)
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    create_in_memory_enrichment_uow,
)
from app.modules.enrichment.adapters.platform.in_memory_item_fields import (
    InMemoryItemFields,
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
from app.modules.enrichment.application.auto_link_item import (
    AutoLinkItem,
    AutoLinkItemCommand,
    ItemLinkOutcome,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.modules.enrichment.domain.link_history import LinkAction, Origin
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.modules.enrichment.domain.rejected_match import RejectedMatch
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import NotFoundError

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
PERSON = TypeRef(id=uuid.uuid4(), slug="person", parent_id=None, field_keys=frozenset())
ITEM = uuid.uuid4()


def source(
    key: str,
    records: dict[str, tuple[str, ...]],
    *,
    keepable: bool = True,
    certain: bool = True,
) -> InMemoryEnrichmentProvider:
    """A people source holding records, each known by its ids."""
    info = ProviderInfo(
        key=key,
        label=key.title(),
        kinds=(RecordKind(key="person", label="People"),),
        storage_allowed=keepable,
        finds_for_certain=certain,
    )
    provider = InMemoryEnrichmentProvider(
        info, {"person": {record: (f"{record} name", {}) for record in records}}
    )
    provider.identifiers.update(records)
    return provider


def snapshot(**attributes: str) -> ItemSnapshot:
    """The item's values, with a text field for each given."""
    return ItemSnapshot(
        name="Frank",
        description=None,
        tags=[],
        attributes=dict(attributes),
        version=datetime(2026, 12, 4, tzinfo=UTC),
        fields={key: FieldInfo(kind=TargetKind.TEXT, label=key) for key in attributes},
    )


class _World:
    """Alice's person item, whose type uses every source given."""

    def __init__(self, *providers: InMemoryEnrichmentProvider) -> None:
        self.providers = providers
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
            history=InMemoryLinkHistory(),
        )
        self.values = InMemoryItemFields()
        self.values.add(ALICE.id, ITEM, snapshot())
        item_types = InMemoryItemTypes()
        item_types.add_type(ALICE.id, PERSON)
        item_types.add_item(ALICE.id, ITEM, ItemType(type=PERSON))
        self.item_types = item_types
        self.use_case = AutoLinkItem(
            create_in_memory_enrichment_uow(self.repos),
            InMemoryAccessGuard(),
            ProviderRegistry(list(providers)),
            InMemoryProviderSettings([p.info.key for p in providers]),
            item_types,
            self.values,
        )

    async def match(self, provider: str, record: str, *ids: str) -> None:
        link = EnrichmentLink.create(ALICE.id, ITEM, provider, "person", record, {})
        link.know(ids)
        await self.repos.links.add(link)

    async def run(self, actor: Actor = ALICE) -> ItemLinkOutcome:
        await self.repos.type_sources.replace_for_type(
            PERSON.id,
            [
                TypeSource.create(ALICE.id, PERSON.id, p.info.key, "person", {})
                for p in self.providers
            ],
            owner_id=ALICE.id,
        )
        return await self.use_case.handle(AutoLinkItemCommand(item_id=ITEM), actor)

    async def links(self) -> dict[str, EnrichmentLink]:
        found = await self.repos.links.list_for_item(
            ITEM, scope=ContentFilter.of(ALICE.id)
        )
        return {link.provider: link for link in found}


def test_linking_needs_permission_to_write_sources() -> None:
    """It saves links."""
    assert AutoLinkItem.access == Content(EnrichmentPermission.SOURCE_WRITE)


async def test_the_one_record_a_shared_id_gives_is_linked_with_its_ids() -> None:
    """Its ids are kept, so it is recognised elsewhere in turn."""
    world = _World(
        source("films", {"p1": ("imdb:nm1",)}),
        source("books", {"A1": ("imdb:nm1", "wikidata:Q1")}),
    )
    await world.match("films", "p1", "imdb:nm1")

    outcome = await world.run()

    [linked] = outcome.linked
    assert (linked.provider, linked.external_id, linked.title) == (
        "books",
        "A1",
        "A1 name",
    )
    links = await world.links()
    assert links["books"].id == linked.link_id
    assert links["books"].identifiers == ("imdb:nm1", "wikidata:Q1")
    assert links["books"].fields == {}
    kept = links["books"].kept
    assert kept is not None
    assert (kept.external_id, kept.identifiers) == ("A1", ("imdb:nm1", "wikidata:Q1"))
    assert (outcome.choose, outcome.failed) == ((), ())
    history = world.repos.history
    assert isinstance(history, InMemoryLinkHistory)
    [(change, _)] = history.recorded
    assert (change.action, change.provider) == (LinkAction.ADDED, "books")
    assert change.origin == Origin(cause="system")


async def test_a_source_that_may_not_be_kept_is_linked_but_keeps_nothing() -> None:
    """The match is made; the record is not kept on it."""
    world = _World(
        source("films", {"p1": ("imdb:nm1",)}),
        source("books", {"A1": ("imdb:nm1",)}, keepable=False),
    )
    await world.match("films", "p1", "imdb:nm1")

    await world.run()

    links = await world.links()
    assert links["books"].external_id == "A1"
    assert links["books"].kept is None


async def test_several_records_are_left_for_the_person_to_pick() -> None:
    """Nothing is guessed."""
    world = _World(
        source("films", {"p1": ("imdb:nm1",)}),
        source("books", {"A1": ("imdb:nm1",), "A2": ("imdb:nm1",)}),
    )
    await world.match("films", "p1", "imdb:nm1")

    outcome = await world.run()

    assert outcome.choose == ("books",)
    assert outcome.linked == ()
    assert list(await world.links()) == ["films"]


async def test_one_record_from_a_source_not_certain_of_its_finds_is_left_to_pick() -> (
    None
):
    """A source whose id belongs to more than one thing never links on its own."""
    world = _World(
        source("films", {"p1": ("imdb:nm1",)}),
        source("parts", {"A1": ("imdb:nm1",)}, certain=False),
    )
    await world.match("films", "p1", "imdb:nm1")

    outcome = await world.run()

    assert outcome.choose == ("parts",)
    assert outcome.linked == ()
    assert list(await world.links()) == ["films"]


async def test_a_source_that_cannot_be_asked_or_read_is_reported() -> None:
    """The others are still linked."""
    books = source("books", {})
    games = source("games", {"G1": ("imdb:nm1",)})
    music = source("music", {"M1": ("imdb:nm1",)})
    world = _World(source("films", {"p1": ("imdb:nm1",)}), books, games, music)
    await world.match("films", "p1", "imdb:nm1")

    async def down(*_: object) -> NoReturn:
        raise ProviderUnavailableError("Books could not be reached.")

    async def gone(*_: object) -> NoReturn:
        raise NotFoundError("Games has no such record.")

    books.find = down  # type: ignore[method-assign, assignment]
    games.fetch = gone  # type: ignore[method-assign, assignment]

    outcome = await world.run()

    assert [r.provider for r in outcome.linked] == ["music"]
    assert outcome.failed == (
        ("books", "Books could not be reached."),
        ("games", "Games has no such record."),
    )


async def test_a_link_made_meanwhile_is_never_replaced() -> None:
    """The person's own pick during the run stands."""
    books = source("books", {"A1": ("imdb:nm1",)})
    world = _World(source("films", {"p1": ("imdb:nm1",)}), books)
    await world.match("films", "p1", "imdb:nm1")
    fetch = books.fetch

    async def linked_by_hand(kind: str, external_id: str) -> object:
        await world.match("books", "mine")
        return await fetch(kind, external_id)

    books.fetch = linked_by_hand  # type: ignore[method-assign, assignment]

    outcome = await world.run()

    assert outcome.linked == ()
    assert (await world.links())["books"].external_id == "mine"


async def test_an_item_linked_nowhere_is_found_by_an_id_in_its_fields() -> None:
    """An ISBN or IMDb id the person typed is as good as a link's."""
    world = _World(source("films", {"p1": ("imdb:nm1000000",)}))
    world.values.add(ALICE.id, ITEM, snapshot(imdb="nm1000000"))

    outcome = await world.run()

    assert [r.external_id for r in outcome.linked] == ["p1"]


async def test_an_item_linked_nowhere_has_nothing_to_go_on() -> None:
    """No source is asked."""
    films = source("films", {"p1": ("imdb:nm1",)})

    outcome = await _World(films).run()

    assert (outcome.linked, outcome.choose, outcome.failed) == ((), (), ())
    assert films.calls == 0


async def test_another_persons_item_is_not_found() -> None:
    """The same answer as for one that does not exist."""
    with pytest.raises(ItemNotFoundError):
        await _World(source("films", {})).run(BOB)


async def test_a_source_that_finds_nothing_is_neither_linked_nor_reported() -> None:
    """Nothing there is an answer, not a failure."""
    world = _World(
        source("films", {"p1": ("imdb:nm1",)}),
        source("books", {}),
        source("music", {"M1": ("imdb:nm1",)}),
    )
    await world.match("films", "p1", "imdb:nm1")

    outcome = await world.run()

    assert [r.provider for r in outcome.linked] == ["music"]
    assert (outcome.choose, outcome.failed) == ((), ())


@pytest.mark.parametrize("at", ["find", "fetch"])
async def test_a_busy_source_says_how_long_to_leave_it(at: str) -> None:
    """Whether asked by id or for the record."""
    books = source("books", {"A1": ("imdb:nm1",)})
    world = _World(source("films", {"p1": ("imdb:nm1",)}), books)
    await world.match("films", "p1", "imdb:nm1")

    async def busy(*_: object) -> NoReturn:
        raise ProviderBusyError("Books is busy.", retry_after=7)

    setattr(books, at, busy)

    outcome = await world.run()

    assert (outcome.failed, outcome.wait) == ((("books", "Books is busy."),), 7)


def named(key: str, record: str, name: str, *ids: str) -> InMemoryEnrichmentProvider:
    """A people source whose one record carries a name and ids."""
    info = ProviderInfo(
        key=key, label=key.title(), kinds=(RecordKind(key="person", label="People"),)
    )
    provider = InMemoryEnrichmentProvider(info, {"person": {record: (name, {})}})
    provider.identifiers[record] = ids
    return provider


async def test_an_item_is_linked_where_its_sources_agree_on_who_it_is() -> None:
    """One result each, named as the item, sharing an IMDb id (#1782)."""
    world = _World(
        named("tmdb", "t1", "Frank", "imdb:nm1", "tmdb:1"),
        named("wikidata", "Q1", "frank", "imdb:nm1"),
    )

    outcome = await world.run()

    links = await world.links()
    assert (links["tmdb"].external_id, links["wikidata"].external_id) == ("t1", "Q1")
    assert {made.because for made in outcome.linked} == {
        "Tmdb and Wikidata agree: IMDb nm1"
    }
    history = world.repos.history
    assert isinstance(history, InMemoryLinkHistory)
    assert [entry.action for entry, _ in history.recorded] == [LinkAction.ADDED] * 2


async def test_a_record_the_person_ruled_out_is_never_linked_by_agreement() -> None:
    """With it gone, one source alone cannot agree."""
    world = _World(
        named("tmdb", "t1", "Frank", "imdb:nm1"),
        named("wikidata", "Q1", "Frank", "imdb:nm1"),
    )
    await world.repos.rejections.add(
        RejectedMatch.create(ALICE.id, ITEM, "tmdb", "person", "t1", "Frank")
    )

    outcome = await world.run()

    assert outcome.linked == ()
    assert await world.links() == {}


async def test_sources_that_do_not_agree_leave_the_item_unlinked() -> None:
    """Nothing in common, or only one source to ask, links nothing."""
    apart = _World(
        named("tmdb", "t1", "Frank", "imdb:nm1"),
        named("wikidata", "Q1", "Frank", "imdb:nm2"),
    )
    alone = _World(named("tmdb", "t1", "Frank", "imdb:nm1"))

    assert (await apart.run()).linked == ()
    assert (await alone.run()).linked == ()


async def test_an_item_with_no_name_type_or_values_is_not_searched() -> None:
    """There is nothing to agree on."""
    sources = (
        named("tmdb", "t1", "", "imdb:nm1"),
        named("wikidata", "Q1", "", "imdb:nm1"),
    )
    nameless = _World(*sources)
    nameless.values.add(ALICE.id, ITEM, replace(snapshot(), name=" "))
    hidden = _World(*sources)
    hidden.values.add(BOB.id, ITEM, snapshot())
    untyped = _World(*sources)
    untyped.item_types.add_item(ALICE.id, ITEM, ItemType(type=None))

    for world in (nameless, hidden, untyped):
        assert (await world.run()).linked == ()
    assert sources[0].calls == 0


async def test_a_source_linked_while_the_others_were_searched_stops_the_agreement() -> (
    None
):
    """The agreement rested on it, so nothing is linked; the person's pick stands."""
    tmdb = named("tmdb", "t1", "Frank", "imdb:nm1")
    world = _World(tmdb, named("wikidata", "Q1", "Frank", "imdb:nm1"))
    search = tmdb.search

    async def linked_by_hand(kind: str, text: str, **options: int) -> object:
        await world.match("tmdb", "mine")
        return await search(kind, text, **options)

    tmdb.search = linked_by_hand  # type: ignore[method-assign, assignment]

    outcome = await world.run()

    assert outcome.linked == ()
    assert set(await world.links()) == {"tmdb"}


async def test_a_record_ruled_out_while_the_sources_were_asked_stops_it() -> None:
    """Even one the other source agreed with."""
    tmdb = named("tmdb", "t1", "Frank", "imdb:nm1")
    world = _World(tmdb, named("wikidata", "Q1", "Frank", "imdb:nm1"))
    fetch = tmdb.fetch

    async def ruled_out_meanwhile(kind: str, external_id: str) -> object:
        await world.repos.rejections.add(
            RejectedMatch.create(ALICE.id, ITEM, "tmdb", "person", "t1", "Frank")
        )
        return await fetch(kind, external_id)

    tmdb.fetch = ruled_out_meanwhile  # type: ignore[method-assign, assignment]

    assert (await world.run()).linked == ()


async def test_ids_a_record_states_count_though_its_search_result_lacks_them() -> None:
    """A source's search gives only its own id; the record names the IMDb one."""
    tmdb = named("tmdb", "t1", "Frank", "imdb:nm1")
    search = tmdb.search

    async def own_id_only(kind: str, text: str, **options: int) -> object:
        return [
            replace(found, identifiers=("tmdb:1",))
            for found in await search(kind, text, **options)
        ]

    tmdb.search = own_id_only  # type: ignore[method-assign, assignment]
    world = _World(tmdb, named("wikidata", "Q1", "Frank", "imdb:nm1"))

    outcome = await world.run()

    assert {made.provider for made in outcome.linked} == {"tmdb", "wikidata"}


async def test_an_id_in_the_items_fields_that_contradicts_stops_it() -> None:
    """The item's own IMDb id says it is someone else."""
    world = _World(
        named("tmdb", "t1", "Frank", "imdb:nm0000001"),
        named("wikidata", "Q1", "Frank", "imdb:nm0000001"),
    )
    world.values.add(ALICE.id, ITEM, snapshot(imdb="nm0000005"))

    assert (await world.run()).linked == ()


async def test_a_source_that_is_busy_or_down_is_reported_and_waited_for() -> None:
    """Not taken as having found nothing."""
    busy = named("tmdb", "t1", "Frank", "imdb:nm1")
    down = named("wikidata", "Q1", "Frank", "imdb:nm1")

    async def refuse(kind: str, text: str, **options: int) -> NoReturn:
        raise ProviderBusyError("Tmdb is busy.", retry_after=7)

    async def gone(kind: str, external_id: str) -> NoReturn:
        raise ProviderUnavailableError("Wikidata is down.")

    busy.search = refuse  # type: ignore[method-assign]
    down.fetch = gone  # type: ignore[method-assign]
    world = _World(busy, down)

    outcome = await world.run()

    assert outcome.linked == ()
    assert set(outcome.failed) == {
        ("tmdb", "Tmdb is busy."),
        ("wikidata", "Wikidata is down."),
    }
    assert outcome.wait == 7


async def test_a_failure_while_agreeing_keeps_the_links_made_by_id() -> None:
    """They are saved by then, so the run can still undo them."""
    films = source("films", {"p1": ("imdb:nm1",)})
    books = source("books", {"A1": ("imdb:nm1",)})
    other = named("wiki", "Q1", "Frank", "viaf:1")

    async def broken(kind: str, text: str, **options: int) -> NoReturn:
        raise RuntimeError("parse error")

    other.search = broken  # type: ignore[method-assign]
    # Two sources left to search by name, so the agreement step is reached.
    world = _World(films, books, other, named("music", "m1", "Frank", "isni:1"))
    await world.match("films", "p1", "imdb:nm1")

    outcome = await world.run()

    assert [made.provider for made in outcome.linked] == ["books"]
