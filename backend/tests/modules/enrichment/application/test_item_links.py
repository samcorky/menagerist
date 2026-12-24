"""Searching a source for an item, linking it to a record and unlinking it."""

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
from app.modules.enrichment.adapters.platform.in_memory_item_types import (
    InMemoryItemTypes,
)
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.application.link_item import LinkItem, LinkItemCommand
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.application.search_candidates import (
    MAX_TEXT_LENGTH,
    PAGE_SIZE,
    SearchCandidates,
    SearchCandidatesQuery,
)
from app.modules.enrichment.application.unlink_item import UnlinkItem, UnlinkItemCommand
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderDisabledError,
    SourceNotUsedError,
    UnknownProviderError,
)
from app.modules.enrichment.domain.link_history import LinkAction, Origin
from app.modules.enrichment.domain.provider import ProviderImage
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ConflictError, NotFoundError, ValidationError

if TYPE_CHECKING:
    from app.modules.enrichment.adapters.providers.in_memory_provider import (
        InMemoryEnrichmentProvider,
    )

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
FILM = TypeRef(id=uuid.uuid4(), slug="film", parent_id=None, field_keys=frozenset())
ITEM, OTHER_ITEM = uuid.uuid4(), uuid.uuid4()


class _World:
    """The use cases over in-memory adapters: Alice's film item set up for `films`."""

    def __init__(
        self,
        films: InMemoryEnrichmentProvider,
        books: InMemoryEnrichmentProvider,
        *,
        enabled: list[str],
        guard: InMemoryAccessGuard | None = None,
    ) -> None:
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
            history=InMemoryLinkHistory(),
        )
        item_types = InMemoryItemTypes()
        item_types.add_type(ALICE.id, FILM)
        item_types.add_item(ALICE.id, ITEM, ItemType(type=FILM))
        item_types.add_item(ALICE.id, OTHER_ITEM, ItemType(type=FILM))
        registry = ProviderRegistry([films, books])
        settings = InMemoryProviderSettings(enabled)
        guard = guard or InMemoryAccessGuard()
        uow = create_in_memory_enrichment_uow(self.repos)
        self.search = SearchCandidates(
            self.repos, guard, registry, settings, item_types
        )
        self.link = LinkItem(uow, guard, registry, settings, item_types)
        self.unlink = UnlinkItem(uow, guard, item_types)

    async def set_up(self, provider: str = "films", kind: str = "movie") -> None:
        await self.repos.type_sources.replace_for_type(
            FILM.id,
            [TypeSource.create(ALICE.id, FILM.id, provider, kind, {})],
            owner_id=ALICE.id,
        )


def test_the_permissions_split_reading_from_changing() -> None:
    """Searching reads; linking and unlinking write."""
    assert SearchCandidates.access == Content(EnrichmentPermission.SOURCE_READ)
    assert LinkItem.access == Content(EnrichmentPermission.SOURCE_WRITE)
    assert UnlinkItem.access == Content(EnrichmentPermission.SOURCE_WRITE)


async def test_a_search_uses_the_kind_the_type_is_set_to(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A film type set to movies finds movies, not people."""
    world = _World(films, books, enabled=["films"])
    await world.set_up(kind="person")

    found = await world.search.handle(
        SearchCandidatesQuery(item_id=ITEM, provider="films", text="keanu"), ALICE
    )

    assert [f.candidate.external_id for f in found.records] == ["p1"]
    assert found.has_more is False


async def test_blank_text_makes_no_request_and_long_text_is_cut(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The source is asked only for something worth asking, and never for a paste."""
    world = _World(films, books, enabled=["films"])
    await world.set_up()

    with pytest.raises(ValidationError):
        await world.search.handle(
            SearchCandidatesQuery(item_id=ITEM, provider="films", text="   "), ALICE
        )
    assert films.calls == 0

    await world.search.handle(
        SearchCandidatesQuery(
            item_id=ITEM, provider="films", text="matrix" + " " * 5 + "x" * 5000
        ),
        ALICE,
    )
    assert films.calls == 1
    assert MAX_TEXT_LENGTH == 200


async def test_a_source_that_is_off_or_unknown_or_not_set_for_the_type_is_refused(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Nothing is asked of a source that is off, missing or not used by the type."""
    world = _World(films, books, enabled=["books"])
    await world.set_up()

    def query(provider: str) -> SearchCandidatesQuery:
        return SearchCandidatesQuery(item_id=ITEM, provider=provider, text="matrix")

    with pytest.raises(ProviderDisabledError):
        await world.search.handle(query("films"), ALICE)
    with pytest.raises(SourceNotUsedError):
        await world.search.handle(query("books"), ALICE)
    with pytest.raises(SourceNotUsedError):
        await world.search.handle(query("nope"), ALICE)
    assert films.calls == books.calls == 0


async def test_an_unknown_provider_set_on_the_type_is_not_found(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A stored source whose provider has gone is refused as unknown."""
    world = _World(films, books, enabled=[])
    await world.set_up(provider="gone")

    with pytest.raises(UnknownProviderError):
        await world.search.handle(
            SearchCandidatesQuery(item_id=ITEM, provider="gone", text="x"), ALICE
        )


async def test_linking_stores_the_record_the_source_resolved(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The link is owned by the person and shows in what the item is offered."""
    world = _World(films, books, enabled=["films"])
    await world.set_up()

    link = await world.link.handle(
        LinkItemCommand(item_id=ITEM, provider="films", external_id="m1"), ALICE
    )

    stored = await world.repos.links.get_for_item(
        ITEM, "films", scope=InMemoryAccessGuard().scope_for(ALICE)
    )
    assert stored is link
    assert (link.owner_id, link.kind, link.external_id) == (ALICE.id, "movie", "m1")
    assert link.fields == {}
    history = world.repos.history
    assert isinstance(history, InMemoryLinkHistory)
    [(change, actor)] = history.recorded
    assert (change.action, change.item_id, change.link_id) == (
        LinkAction.ADDED,
        ITEM,
        link.id,
    )
    assert (change.origin, actor) == (Origin(cause="edit"), ALICE)


async def test_linking_keeps_the_ids_other_sources_share(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """So the same film found at another source is known to be this item."""
    films.identifiers = {"m1": ("imdb:tt0133093", "wikidata:Q83495")}
    world = _World(films, books, enabled=["films"])
    await world.set_up()

    link = await world.link.handle(
        LinkItemCommand(item_id=ITEM, provider="films", external_id="m1"), ALICE
    )

    assert link.identifiers == ("imdb:tt0133093", "wikidata:Q83495")


async def test_linking_a_record_the_source_does_not_have_is_refused(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Nothing is stored for an id the source cannot find."""
    world = _World(films, books, enabled=["films"])
    await world.set_up()

    with pytest.raises(NotFoundError):
        await world.link.handle(
            LinkItemCommand(item_id=ITEM, provider="films", external_id="nope"), ALICE
        )

    scope = InMemoryAccessGuard().scope_for(ALICE)
    assert await world.repos.links.list_for_item(ITEM, scope=scope) == []


async def test_an_item_already_linked_to_a_source_must_be_unlinked_first(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A second link to the same source is a conflict."""
    world = _World(films, books, enabled=["films"])
    await world.set_up()
    command = LinkItemCommand(item_id=ITEM, provider="films", external_id="m1")
    await world.link.handle(command, ALICE)

    with pytest.raises(ConflictError):
        await world.link.handle(command, ALICE)


async def test_two_items_can_be_linked_to_one_record(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Two copies of one film are two items matched to one record."""
    world = _World(films, books, enabled=["films"])
    await world.set_up()

    for item in (ITEM, OTHER_ITEM):
        await world.link.handle(
            LinkItemCommand(item_id=item, provider="films", external_id="m1"), ALICE
        )

    scope = InMemoryAccessGuard().scope_for(ALICE)
    assert len(await world.repos.links.list_for_record("films", "m1", scope=scope)) == 2


async def test_a_result_says_how_many_other_items_are_matched_to_it(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The item being searched for does not count: only its other copies do."""
    world = _World(films, books, enabled=["films"])
    await world.set_up()
    await world.link.handle(
        LinkItemCommand(item_id=OTHER_ITEM, provider="films", external_id="m1"), ALICE
    )

    page = await world.search.handle(
        SearchCandidatesQuery(item_id=ITEM, provider="films", text="matrix"), ALICE
    )
    own = await world.search.handle(
        SearchCandidatesQuery(item_id=OTHER_ITEM, provider="films", text="matrix"),
        ALICE,
    )

    assert [(f.candidate.external_id, f.other_items) for f in page.records] == [
        ("m1", 1),
        ("m2", 0),
    ]
    assert [f.other_items for f in own.records] == [0, 0]


async def test_a_search_is_read_a_page_at_a_time(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A full page says there is more; the page after it holds the rest."""
    many = type(films)(
        films.info,
        {"movie": {f"m{n}": (f"Matrix {n}", {}) for n in range(PAGE_SIZE + 3)}},
    )
    world = _World(many, books, enabled=["films"])
    await world.set_up()

    def query(offset: int) -> SearchCandidatesQuery:
        return SearchCandidatesQuery(
            item_id=ITEM, provider="films", text="matrix", offset=offset
        )

    first = await world.search.handle(query(0), ALICE)
    second = await world.search.handle(query(PAGE_SIZE), ALICE)
    before = await world.search.handle(query(-5), ALICE)

    assert (len(first.records), first.has_more) == (PAGE_SIZE, True)
    assert (len(second.records), second.has_more) == (3, False)
    assert second.records[0].candidate.external_id == f"m{PAGE_SIZE}"
    assert before.records[0].candidate.external_id == "m0"


async def test_unlinking_removes_the_link_and_repeating_it_is_quiet(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Two tabs unlinking at once do not fight."""
    world = _World(films, books, enabled=["films"])
    await world.set_up()
    await world.link.handle(
        LinkItemCommand(item_id=ITEM, provider="films", external_id="m1"), ALICE
    )
    command = UnlinkItemCommand(item_id=ITEM, provider="films")

    await world.unlink.handle(command, ALICE)
    await world.unlink.handle(command, ALICE)

    scope = InMemoryAccessGuard().scope_for(ALICE)
    assert await world.repos.links.list_for_item(ITEM, scope=scope) == []
    history = world.repos.history
    assert isinstance(history, InMemoryLinkHistory)
    assert [change.action for change, _ in history.recorded] == [
        LinkAction.ADDED,
        LinkAction.REMOVED,
    ]


async def test_a_person_can_unlink_while_the_source_is_off(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Letting go of a match never depends on the switch."""
    world = _World(films, books, enabled=[])
    await world.set_up()
    scope = InMemoryAccessGuard().scope_for(ALICE)
    await world.repos.links.add(
        EnrichmentLink.create(ALICE.id, ITEM, "films", "movie", "m1", {})
    )

    await world.unlink.handle(UnlinkItemCommand(item_id=ITEM, provider="films"), ALICE)

    assert await world.repos.links.list_for_item(ITEM, scope=scope) == []


async def test_another_persons_item_is_not_found_for_all_three(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Bob learns nothing about Alice's items."""
    world = _World(films, books, enabled=["films"])
    await world.set_up()

    with pytest.raises(ItemNotFoundError):
        await world.search.handle(
            SearchCandidatesQuery(item_id=ITEM, provider="films", text="x"), BOB
        )
    with pytest.raises(ItemNotFoundError):
        await world.link.handle(
            LinkItemCommand(item_id=ITEM, provider="films", external_id="m1"), BOB
        )
    with pytest.raises(ItemNotFoundError):
        await world.unlink.handle(
            UnlinkItemCommand(item_id=ITEM, provider="films"), BOB
        )


async def test_linking_keeps_the_picture_the_record_offers(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """So a card can show it without asking the source."""
    films.images["m1"] = ProviderImage(content_type="image/jpeg", data=b"x")
    world = _World(films, books, enabled=["films"])
    await world.set_up()

    link = await world.link.handle(
        LinkItemCommand(item_id=ITEM, provider="films", external_id="m1"), ALICE
    )

    assert link.image == "m1"
