"""Where else an item can be matched, going by the ids of the records it already is."""

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, NoReturn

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
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.application.suggest_item_matches import (
    SuggestItemMatches,
    SuggestItemMatchesQuery,
)
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderUnavailableError,
)
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from app.modules.enrichment.application.look_up_records import LookupGroup

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
PERSON = TypeRef(id=uuid.uuid4(), slug="person", parent_id=None, field_keys=frozenset())
ITEM = uuid.uuid4()
UNTYPED = uuid.uuid4()


def source(
    key: str, kind: str, records: dict[str, tuple[str, ...]]
) -> InMemoryEnrichmentProvider:
    """A source holding records of `kind`, each known by its ids."""
    info = ProviderInfo(
        key=key, label=key.title(), kinds=(RecordKind(key=kind, label="Them"),)
    )
    provider = InMemoryEnrichmentProvider(
        info, {kind: {record: ("Frank", {}) for record in records}}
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
    """Alice's person item, whose type uses the sources named in `uses`."""

    def __init__(
        self,
        *providers: InMemoryEnrichmentProvider,
        uses: tuple[str, ...],
        off: tuple[str, ...] = (),
    ) -> None:
        self.providers = {p.info.key: p for p in providers}
        self.uses = uses
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
        )
        self.values = InMemoryItemFields()
        self.values.add(ALICE.id, ITEM, snapshot())
        item_types = InMemoryItemTypes()
        item_types.add_type(ALICE.id, PERSON)
        item_types.add_item(ALICE.id, ITEM, ItemType(type=PERSON))
        item_types.add_item(ALICE.id, UNTYPED, ItemType(type=None))
        self.query = SuggestItemMatches(
            self.repos,
            InMemoryAccessGuard(),
            ProviderRegistry(list(providers)),
            InMemoryProviderSettings([k for k in self.providers if k not in off]),
            item_types,
            self.values,
        )

    async def match(self, provider: str, record: str, *ids: str) -> None:
        """Match the item to a record at a source, keeping the record's ids."""
        kind = self.providers[provider].info.kinds[0].key
        link = EnrichmentLink.create(ALICE.id, ITEM, provider, kind, record, {})
        link.know(ids)
        await self.repos.links.add(link)

    async def suggest(
        self, item: uuid.UUID = ITEM, actor: Actor = ALICE
    ) -> list[LookupGroup]:
        await self.repos.type_sources.replace_for_type(
            PERSON.id,
            [
                TypeSource.create(
                    ALICE.id, PERSON.id, key, self.providers[key].info.kinds[0].key, {}
                )
                for key in self.uses
            ],
            owner_id=ALICE.id,
        )
        return await self.query.handle(SuggestItemMatchesQuery(item_id=item), actor)


def found(groups: list[LookupGroup]) -> dict[str, list[str]]:
    """The records suggested at each source."""
    return {g.provider: [r.candidate.external_id for r in g.records] for g in groups}


def test_suggesting_needs_permission_to_read_sources() -> None:
    """It only reads; matching is its own action."""
    assert SuggestItemMatches.access == Content(EnrichmentPermission.SOURCE_READ)


async def test_the_types_other_sources_are_suggested_by_shared_id() -> None:
    """The matched source is not asked again, and nothing is saved."""
    films = source("films", "person", {"p1": ("imdb:nm1",)})
    books = source("books", "author", {"A1": ("imdb:nm1",), "A2": ("imdb:nm2",)})
    world = _World(films, books, uses=("films", "books"))
    await world.match("films", "p1", "imdb:nm1")

    groups = await world.suggest()

    assert found(groups) == {"books": ["A1"]}
    assert (groups[0].kind, groups[0].provider_label) == ("author", "Books")
    assert films.calls == 0
    assert (
        len(
            await world.repos.links.list_for_item(
                ITEM, scope=ContentFilter.of(ALICE.id)
            )
        )
        == 1
    )


async def test_a_source_outside_the_type_bridges_but_is_not_suggested() -> None:
    """It may know the ids two of the type's sources need to meet."""
    films = source("films", "person", {"p1": ("imdb:nm1",)})
    books = source("books", "author", {"A1": ("olauthor:OL1A",)})
    bridge = source("bridge", "person", {"Q1": ("imdb:nm1", "olauthor:OL1A")})
    world = _World(films, books, bridge, uses=("films", "books"))
    await world.match("films", "p1", "imdb:nm1")

    assert found(await world.suggest()) == {"books": ["A1"]}


async def test_several_records_are_not_a_suggestion() -> None:
    """Which one is meant is for the person, through the ordinary search."""
    films = source("films", "person", {"p1": ("imdb:nm1",)})
    books = source("books", "author", {"A1": ("imdb:nm1",), "A2": ("imdb:nm1",)})
    world = _World(films, books, uses=("films", "books"))
    await world.match("films", "p1", "imdb:nm1")

    assert await world.suggest() == []


async def test_a_source_of_the_type_that_cannot_be_asked_says_so() -> None:
    """A failing bridge stays quiet; the type's own source is worth knowing about."""
    films = source("films", "person", {"p1": ("imdb:nm1",)})
    books = source("books", "author", {})
    bridge = source("bridge", "person", {})

    async def fail(*_: object) -> NoReturn:
        raise ProviderUnavailableError("It could not be reached.")

    books.find = fail  # type: ignore[method-assign, assignment]
    bridge.find = fail  # type: ignore[method-assign, assignment]
    world = _World(films, books, bridge, uses=("films", "books"))
    await world.match("films", "p1", "imdb:nm1")

    groups = await world.suggest()

    assert [(g.provider, g.failure) for g in groups] == [
        ("books", "It could not be reached.")
    ]


@pytest.mark.parametrize("case", ["unmatched", "no_ids", "all_matched", "off"])
async def test_nothing_is_asked_when_there_is_nothing_to_look_for(case: str) -> None:
    """No match, no shared id, nowhere left, or the source is off."""
    films = source("films", "person", {"p1": ("imdb:nm1",)})
    books = source("books", "author", {"A1": ("imdb:nm1",)})
    world = _World(
        films, books, uses=("films", "books"), off=("books",) if case == "off" else ()
    )
    if case != "unmatched":
        await world.match("films", "p1", *(() if case == "no_ids" else ("imdb:nm1",)))
    if case == "all_matched":
        await world.match("books", "A1", "imdb:nm1")

    assert await world.suggest() == []
    assert (films.calls, books.calls) == (0, 0)


async def test_an_item_with_no_type_has_no_sources_to_suggest() -> None:
    """Sources belong to types."""
    films = source("films", "person", {"p1": ()})

    assert await _World(films, uses=()).suggest(UNTYPED) == []


async def test_another_persons_item_is_not_found() -> None:
    """The same answer as for one that does not exist."""
    films = source("films", "person", {"p1": ()})

    with pytest.raises(ItemNotFoundError):
        await _World(films, uses=("films",)).suggest(actor=BOB)
