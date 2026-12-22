"""The same record at the person's other sources, met only through shared ids."""

import uuid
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
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.find_elsewhere import (
    FindElsewhere,
    FindElsewhereQuery,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import ProviderUnavailableError
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import NotFoundError

if TYPE_CHECKING:
    from app.modules.enrichment.application.look_up_records import LookupGroup

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
HERBERT_ITEM = uuid.uuid4()
AUTHOR_TYPE = uuid.uuid4()


def source(key: str, kind: str, record: str, *ids: str) -> InMemoryEnrichmentProvider:
    """A source with one record of `kind`, known by `ids`."""
    info = ProviderInfo(
        key=key, label=key.title(), kinds=(RecordKind(key=kind, label="Them"),)
    )
    provider = InMemoryEnrichmentProvider(info, {kind: {record: ("Frank", {})}})
    provider.identifiers[record] = ids
    return provider


class _World:
    def __init__(
        self, *providers: InMemoryEnrichmentProvider, off: tuple[str, ...] = ()
    ) -> None:
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
        )
        self.query = FindElsewhere(
            self.repos,
            InMemoryAccessGuard(),
            ProviderRegistry(list(providers)),
            InMemoryProviderSettings(
                [p.info.key for p in providers if p.info.key not in off]
            ),
        )

    async def find(
        self, provider: str = "films", kind: str = "person", record: str = "p1"
    ) -> list[LookupGroup]:
        return await self.query.handle(
            FindElsewhereQuery(provider=provider, kind=kind, external_id=record),
            ALICE,
        )


def found(groups: list[LookupGroup]) -> dict[str, list[str]]:
    """The records each source answered with."""
    return {g.provider: [r.candidate.external_id for r in g.records] for g in groups}


def test_finding_elsewhere_needs_permission_to_read_sources() -> None:
    """It reads outside records and the person's own links, and changes nothing."""
    assert FindElsewhere.access == Content(EnrichmentPermission.SOURCE_READ)


async def test_a_shared_id_finds_the_record_at_each_other_source() -> None:
    """A source calling people authors is asked for its authors."""
    films = source("films", "person", "p1", "imdb:nm1")
    books = source("books", "author", "A1", "imdb:nm1")
    other = source("other", "person", "z", "imdb:nm2")
    unrelated = source("games", "game", "g", "imdb:nm1")

    groups = await _World(films, books, other, unrelated).find()

    assert found(groups) == {"books": ["A1"]}
    [group] = groups
    assert (group.kind, group.kind_label, group.provider_label) == (
        "author",
        "Them",
        "Books",
    )
    assert unrelated.calls == 0


async def test_ids_one_source_gives_are_passed_to_those_that_found_nothing() -> None:
    """A source that knows more ids bridges to one that shares none of the first."""
    films = source("films", "person", "p1", "imdb:nm1")
    books = source("books", "author", "A1", "olauthor:OL1A")
    bridge = source("bridge", "person", "Q1", "imdb:nm1", "olauthor:OL1A")

    # Asked first, the books source knows none of the ids yet.
    groups = await _World(films, books, bridge).find()

    assert found(groups) == {"books": ["A1"], "bridge": ["Q1"]}
    assert books.calls == 2


async def test_nothing_learned_means_nothing_is_asked_twice() -> None:
    """A second round only follows a new id."""
    films = source("films", "person", "p1", "imdb:nm1")
    books = source("books", "author", "A1", "olauthor:OL1A")

    assert await _World(films, books).find() == []
    assert books.calls == 1


async def test_a_record_with_no_shared_id_asks_no_other_source() -> None:
    """There is nothing to meet on."""
    films = source("films", "person", "p1")
    books = source("books", "author", "A1", "imdb:nm1")

    assert await _World(films, books).find() == []
    assert books.calls == 0


async def test_a_source_that_is_off_is_not_asked() -> None:
    """Off means never contacted."""
    films = source("films", "person", "p1", "imdb:nm1")
    books = source("books", "author", "A1", "imdb:nm1")

    assert await _World(films, books, off=("books",)).find() == []
    assert books.calls == 0


async def test_a_source_that_cannot_be_asked_says_so() -> None:
    """The others are still answered."""
    films = source("films", "person", "p1", "imdb:nm1")
    books = source("books", "author", "A1", "imdb:nm1")
    down = source("down", "person", "x", "imdb:nm1")
    asked: list[str] = []

    async def fail(*_: object) -> NoReturn:
        asked.append("find")
        raise ProviderUnavailableError("Down could not be reached.")

    down.find = fail  # type: ignore[method-assign, assignment]

    groups = await _World(films, books, down).find()

    assert [(g.provider, g.failure) for g in groups] == [
        ("books", None),
        ("down", "Down could not be reached."),
    ]
    assert asked == ["find"]


async def test_what_is_yours_and_the_types_that_take_it_come_with_each() -> None:
    """Alice's item matched there, never Bob's."""
    films = source("films", "person", "p1", "imdb:nm1")
    books = source("books", "author", "A1", "imdb:nm1")
    world = _World(films, books)
    for owner, item in ((ALICE, HERBERT_ITEM), (BOB, uuid.uuid4())):
        await world.repos.links.add(
            EnrichmentLink.create(owner.id, item, "books", "author", "A1", {})
        )
    await world.repos.type_sources.replace_for_type(
        AUTHOR_TYPE,
        [TypeSource.create(ALICE.id, AUTHOR_TYPE, "books", "author", {})],
        owner_id=ALICE.id,
    )

    [group] = await world.find()

    assert group.records[0].item_ids == (HERBERT_ITEM,)
    assert group.type_ids == (AUTHOR_TYPE,)


async def test_the_record_must_be_at_a_turned_on_source() -> None:
    """The same answer as for its page."""
    films = source("films", "person", "p1", "imdb:nm1")

    with pytest.raises(NotFoundError):
        await _World(films, off=("films",)).find()
    with pytest.raises(NotFoundError):
        await _World(films).find(kind="movie")
