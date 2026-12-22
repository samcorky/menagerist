"""Choosing which sources enrich an item type, and what an item is offered."""

import uuid
from datetime import UTC, datetime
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
from app.modules.enrichment.application.get_type_sources import (
    GetTypeSources,
    GetTypeSourcesQuery,
)
from app.modules.enrichment.application.list_item_sources import (
    ListItemSources,
    ListItemSourcesQuery,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.application.set_type_sources import (
    SetTypeSources,
    SetTypeSourcesCommand,
    SourceChoice,
)
from app.modules.enrichment.domain.combined_review import entry_key
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    TypeNotFoundError,
    UnknownProviderError,
    UnknownRecordKindError,
)
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ForbiddenError, ValidationError
from app.shared_kernel.field_hash import value_hash

if TYPE_CHECKING:
    from app.modules.enrichment.adapters.providers.in_memory_provider import (
        InMemoryEnrichmentProvider,
    )

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
FILM = TypeRef(
    id=uuid.uuid4(),
    slug="film",
    parent_id=None,
    field_keys=frozenset({"title", "year"}),
)
MEMORABILIA = TypeRef(
    id=uuid.uuid4(), slug="memorabilia", parent_id=None, field_keys=frozenset()
)
POSTER = TypeRef(
    id=uuid.uuid4(),
    slug="poster",
    parent_id=MEMORABILIA.id,
    field_keys=frozenset({"size"}),
)
ITEM, POSTER_ITEM, UNTYPED, BOBS_ITEM = (uuid.uuid4() for _ in range(4))


class _World:
    """The use cases wired over in-memory adapters, with Alice's types and items."""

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
        )
        self.item_types = InMemoryItemTypes()
        for type_ref in (FILM, MEMORABILIA, POSTER):
            self.item_types.add_type(ALICE.id, type_ref)
        self.item_types.add_item(ALICE.id, ITEM, ItemType(type=FILM))
        self.item_types.add_item(ALICE.id, POSTER_ITEM, ItemType(type=POSTER))
        self.item_types.add_item(ALICE.id, UNTYPED, ItemType(type=None))
        self.item_types.add_item(BOB.id, BOBS_ITEM, ItemType(type=FILM))
        self.settings = InMemoryProviderSettings(enabled)
        registry = ProviderRegistry([films, books])
        guard = guard or InMemoryAccessGuard()
        self.uow = create_in_memory_enrichment_uow(self.repos)
        self.set = SetTypeSources(
            self.uow, guard, registry, self.settings, self.item_types
        )
        self.get = GetTypeSources(
            self.repos, guard, registry, self.settings, self.item_types
        )
        self.items = InMemoryItemFields()
        self.list = ListItemSources(
            self.repos, guard, registry, self.settings, self.item_types, self.items
        )

    async def choose(
        self, type_id: uuid.UUID, *choices: SourceChoice, actor: Actor = ALICE
    ) -> None:
        await self.set.handle(
            SetTypeSourcesCommand(type_id=type_id, sources=list(choices)), actor
        )


def _movie() -> SourceChoice:
    return SourceChoice(provider="films", kind="movie", mapping={"year": "year"})


def test_setting_and_reading_sources_need_their_own_permissions() -> None:
    """Writing is gated apart from reading, both on the owner's content."""
    assert SetTypeSources.access == Content(EnrichmentPermission.SOURCE_WRITE)
    assert GetTypeSources.access == Content(EnrichmentPermission.SOURCE_READ)
    assert ListItemSources.access == Content(EnrichmentPermission.SOURCE_READ)


async def test_chosen_sources_are_saved_and_read_back_with_their_names(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The type editor sees the provider and kind names and whether it is on."""
    world = _World(films, books, enabled=["films"])
    await world.choose(FILM.id, _movie())

    [view] = await world.get.handle(GetTypeSourcesQuery(type_id=FILM.id), ALICE)

    assert (view.provider_label, view.kind_label) == ("Film database", "Movies")
    assert view.mapping == {"year": "year"}
    assert view.enabled is True


async def test_sources_keep_the_order_they_were_chosen_in(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The first chosen is first when read back and when an item is offered them."""
    world = _World(films, books, enabled=["films", "books"])
    book = SourceChoice(provider="books", kind="book")
    await world.choose(FILM.id, book, _movie())

    views = await world.get.handle(GetTypeSourcesQuery(type_id=FILM.id), ALICE)
    offered = await world.list.handle(ListItemSourcesQuery(item_id=ITEM), ALICE)

    assert [v.provider for v in views] == ["books", "films"]
    assert [o.provider for o in offered] == ["books", "films"]

    await world.choose(FILM.id, _movie(), book)

    views = await world.get.handle(GetTypeSourcesQuery(type_id=FILM.id), ALICE)
    assert [v.provider for v in views] == ["films", "books"]


async def test_a_source_that_is_off_is_kept_and_shown_as_off(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Turning a source off later changes nothing the person chose."""
    world = _World(films, books, enabled=[])
    await world.choose(FILM.id, _movie())

    [view] = await world.get.handle(GetTypeSourcesQuery(type_id=FILM.id), ALICE)

    assert (view.provider, view.enabled) == ("films", False)


async def test_a_second_choice_replaces_the_first(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The list is replaced as a whole; an empty one clears it."""
    world = _World(films, books, enabled=["films", "books"])
    await world.choose(FILM.id, _movie(), SourceChoice(provider="books", kind="book"))
    await world.choose(FILM.id, SourceChoice(provider="books", kind="book"))

    views = await world.get.handle(GetTypeSourcesQuery(type_id=FILM.id), ALICE)
    assert [v.provider for v in views] == ["books"]

    await world.choose(FILM.id)
    assert await world.get.handle(GetTypeSourcesQuery(type_id=FILM.id), ALICE) == []


async def test_an_unknown_provider_is_refused(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A removed or misspelt provider cannot be chosen."""
    world = _World(films, books, enabled=["films"])

    with pytest.raises(UnknownProviderError):
        await world.choose(FILM.id, SourceChoice(provider="nope", kind="movie"))


async def test_a_kind_the_provider_does_not_search_is_refused(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Books are not a kind of record in the film database."""
    world = _World(films, books, enabled=["films"])

    with pytest.raises(UnknownRecordKindError):
        await world.choose(FILM.id, SourceChoice(provider="films", kind="book"))


async def test_a_mapping_to_a_field_the_type_lacks_is_refused(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A mapping can only target fields of the type, its parent fields included."""
    world = _World(films, books, enabled=["films"])
    choice = SourceChoice(provider="films", kind="movie", mapping={"year": "missing"})

    with pytest.raises(ValidationError):
        await world.choose(FILM.id, choice)


async def test_a_rank_is_saved_and_read_back(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Where a source goes first for a field is kept with the source."""
    world = _World(films, books, enabled=["films"])
    choice = SourceChoice(provider="films", kind="movie", field_rank={"name": 0})

    await world.choose(FILM.id, choice)

    saved = await world.repos.type_sources.list_for_type(
        FILM.id, scope=InMemoryAccessGuard().scope_for(ALICE)
    )
    assert [source.field_rank for source in saved] == [{"name": 0}]


async def test_a_rank_for_a_field_the_type_lacks_is_refused(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A source can only be preferred for fields the type has."""
    world = _World(films, books, enabled=["films"])
    choice = SourceChoice(provider="films", kind="movie", field_rank={"missing": 0})

    with pytest.raises(ValidationError):
        await world.choose(FILM.id, choice)


async def test_two_sources_from_one_provider_are_refused(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """One kind of record per provider on a type."""
    world = _World(films, books, enabled=["films"])

    with pytest.raises(ValidationError):
        await world.choose(
            FILM.id, _movie(), SourceChoice(provider="films", kind="person")
        )


async def test_another_persons_type_is_not_found_for_every_use_case(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Bob cannot set, read or learn of Alice's types or items."""
    world = _World(films, books, enabled=["films"])

    with pytest.raises(TypeNotFoundError):
        await world.choose(FILM.id, _movie(), actor=BOB)
    with pytest.raises(TypeNotFoundError):
        await world.get.handle(GetTypeSourcesQuery(type_id=FILM.id), BOB)
    with pytest.raises(ItemNotFoundError):
        await world.list.handle(ListItemSourcesQuery(item_id=ITEM), BOB)


async def test_the_guard_runs_first(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Without the permission nothing is read or written."""
    guard = InMemoryAccessGuard(deny=True)
    world = _World(films, books, enabled=["films"], guard=guard)

    with pytest.raises(ForbiddenError):
        await world.choose(FILM.id, _movie())


async def test_an_item_is_offered_its_types_sources_that_are_on(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A source that is off is not offered, so there is no button for it."""
    world = _World(films, books, enabled=["films"])
    await world.choose(FILM.id, _movie(), SourceChoice(provider="books", kind="book"))

    offered = await world.list.handle(ListItemSourcesQuery(item_id=ITEM), ALICE)

    assert [(o.provider, o.kind_label, o.link) for o in offered] == [
        ("films", "Movies", None)
    ]


async def test_an_item_with_no_sources_or_no_type_is_offered_nothing(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Types without a source look exactly as they do today."""
    world = _World(films, books, enabled=["films"])

    assert await world.list.handle(ListItemSourcesQuery(item_id=ITEM), ALICE) == []
    assert await world.list.handle(ListItemSourcesQuery(item_id=UNTYPED), ALICE) == []


async def test_a_subtype_uses_its_parents_sources_until_it_sets_its_own(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Its own list replaces the parent list; the two are never merged."""
    world = _World(films, books, enabled=["films", "books"])
    await world.choose(MEMORABILIA.id, SourceChoice(provider="films", kind="movie"))

    inherited = await world.list.handle(
        ListItemSourcesQuery(item_id=POSTER_ITEM), ALICE
    )
    await world.choose(POSTER.id, SourceChoice(provider="books", kind="book"))
    own = await world.list.handle(ListItemSourcesQuery(item_id=POSTER_ITEM), ALICE)

    assert [o.provider for o in inherited] == ["films"]
    assert [o.provider for o in own] == ["books"]


async def test_an_offered_source_carries_the_link_the_item_already_has(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """The button can go straight to re-enriching a matched item."""
    world = _World(films, books, enabled=["films"])
    await world.choose(FILM.id, _movie())
    link = EnrichmentLink.create(ALICE.id, ITEM, "films", "movie", "m1", {})
    await world.repos.links.add(link)

    [offered] = await world.list.handle(ListItemSourcesQuery(item_id=ITEM), ALICE)

    assert offered.link is link


async def test_a_provider_that_has_gone_is_not_offered_and_shows_as_off(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """An old pack or a removed provider leaves a stored source nothing can use."""
    world = _World(films, books, enabled=["films"])
    stale = SourceChoice(provider="films", kind="movie")
    await world.choose(FILM.id, stale)
    # The registry the reads use no longer has the provider.
    registry = ProviderRegistry([books])
    reads = GetTypeSources(
        world.repos, InMemoryAccessGuard(), registry, world.settings, world.item_types
    )
    items = ListItemSources(
        world.repos,
        InMemoryAccessGuard(),
        registry,
        world.settings,
        world.item_types,
        world.items,
    )

    [view] = await reads.handle(GetTypeSourcesQuery(type_id=FILM.id), ALICE)

    assert (view.provider_label, view.enabled) == ("films", False)
    assert await items.handle(ListItemSourcesQuery(item_id=ITEM), ALICE) == []


async def test_a_kind_the_provider_stopped_offering_is_not_offered(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A stored kind the provider no longer searches is skipped, not an error."""
    world = _World(films, books, enabled=["films"])
    await world.repos.type_sources.replace_for_type(
        FILM.id,
        [TypeSource.create(ALICE.id, FILM.id, "films", "retired-kind", {})],
        owner_id=ALICE.id,
    )

    assert await world.list.handle(ListItemSourcesQuery(item_id=ITEM), ALICE) == []


async def test_a_mapping_may_send_a_field_to_the_items_name_description_or_tags(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """Those fields belong to every item, so a mapping may name them."""
    world = _World(films, books, enabled=["films"])
    choice = SourceChoice(
        provider="films",
        kind="movie",
        mapping={"title": "name", "plot": "description", "genres": "tags"},
    )

    await world.choose(FILM.id, choice)

    [view] = await world.get.handle(GetTypeSourcesQuery(type_id=FILM.id), ALICE)
    assert view.mapping == choice.mapping


async def test_each_source_says_which_fields_still_hold_what_it_gave(
    films: InMemoryEnrichmentProvider, books: InMemoryEnrichmentProvider
) -> None:
    """A value since changed is no longer the source's; a list keeps its entries."""
    world = _World(films, books, enabled=["films"])
    await world.choose(FILM.id, _movie())
    world.items.add(
        ALICE.id,
        ITEM,
        ItemSnapshot(
            name="The Matrix",
            description="Mine",
            tags=[],
            attributes={"year": 1999, "cast": ["Reeves", "Me"]},
            version=datetime(2026, 12, 5, tzinfo=UTC),
            fields={
                "name": FieldInfo(kind=TargetKind.TEXT, label="Name"),
                "description": FieldInfo(kind=TargetKind.LONGTEXT, label="About"),
                "year": FieldInfo(kind=TargetKind.NUMBER, label="Year"),
                "cast": FieldInfo(kind=TargetKind.ORDERED_LIST, label="Cast"),
            },
        ),
    )
    link = EnrichmentLink.create(
        ALICE.id,
        ITEM,
        "films",
        "movie",
        "m1",
        {"release_year": value_hash(1999), "overview": value_hash("Theirs")},
    )
    link.attribute({"release_year": "year", "overview": "description", "x": "name"})
    link.remember({"cast": [entry_key("Reeves")]})
    await world.repos.links.add(link)

    [source] = await world.list.handle(ListItemSourcesQuery(item_id=ITEM), ALICE)

    assert source.gave == ("Year", "Cast")
    assert source.gave_keys == ("year", "cast")
    assert link.targets == {"release_year": "year", "overview": "description"}
