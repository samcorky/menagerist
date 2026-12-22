"""One record's page: the record, what its source links to it, and which are yours."""

import uuid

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
from app.modules.enrichment.application import look_up_source_record
from app.modules.enrichment.application.look_up_source_record import (
    LookUpSourceRecord,
    LookUpSourceRecordQuery,
    SourceRecordView,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import ProviderUnavailableError
from app.modules.enrichment.domain.provider import (
    Candidate,
    ProviderImage,
    ProviderInfo,
    RecordKind,
    RelatedRecords,
    SourceRecord,
)
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import NotFoundError

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
DUNE_ITEM = uuid.uuid4()
VILLENEUVE_ITEM = uuid.uuid4()
FILM_TYPE = uuid.uuid4()
PERSON_TYPE = uuid.uuid4()

FILMS = ProviderInfo(
    key="films",
    label="Films DB",
    kinds=(
        RecordKind(key="movie", label="Films"),
        RecordKind(key="person", label="People"),
    ),
)
BOOKS = ProviderInfo(
    key="books",
    label="Books DB",
    kinds=(RecordKind(key="author", label="Authors"),),
)

PERSON = (
    RelatedRecords(
        key="directors",
        label="Directed by",
        kind="person",
        records=(
            Candidate(external_id="1", title="Denis Villeneuve"),
            Candidate(external_id="2", title="Someone Else"),
        ),
    ),
    RelatedRecords(
        key="sequels",
        label="Sequels",
        kind="movie",
        records=(Candidate(external_id="11", title="Dune: Part Two"),),
    ),
)


class _World:
    """A films source whose Dune (film 10) links to two directors and a sequel."""

    def __init__(self, *, enabled: tuple[str, ...] = ("films", "books")) -> None:
        self.films = InMemoryEnrichmentProvider(
            FILMS,
            {
                "movie": {"10": ("Dune", {}), "11": ("Dune: Part Two", {})},
                "person": {"1": ("Denis Villeneuve", {})},
            },
        )
        self.films.summaries["10"] = "Paul Atreides goes to Arrakis."
        self.films.related["10"] = PERSON
        self.films.images["10"] = ProviderImage(content_type="image/png", data=b"")
        self.books = InMemoryEnrichmentProvider(
            BOOKS, {"author": {"A1": ("Denis Villeneuve", {})}}
        )
        self.books.images["A1"] = ProviderImage(content_type="image/png", data=b"")
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
        )
        self.query = LookUpSourceRecord(
            self.repos,
            InMemoryAccessGuard(),
            ProviderRegistry([self.films, self.books]),
            InMemoryProviderSettings(list(enabled)),
        )

    async def link(
        self,
        item: uuid.UUID,
        provider: str,
        kind: str,
        external_id: str,
        owner: Actor = ALICE,
    ) -> None:
        await self.repos.links.add(
            EnrichmentLink.create(owner.id, item, provider, kind, external_id, {})
        )

    async def page(
        self, kind: str = "movie", external_id: str = "10", actor: Actor = ALICE
    ) -> SourceRecordView:
        return await self.query.handle(
            LookUpSourceRecordQuery(
                provider="films", kind=kind, external_id=external_id
            ),
            actor,
        )


def test_looking_up_a_record_needs_permission_to_read_sources() -> None:
    """It reads an outside record and the person's own links, and changes nothing."""
    assert LookUpSourceRecord.access == Content(EnrichmentPermission.SOURCE_READ)


async def test_the_page_names_the_record_its_source_and_its_summary() -> None:
    """The record as its source shows it, with the source's longer description."""
    view = await _World().page()

    assert (view.provider, view.provider_label) == ("films", "Films DB")
    assert (view.kind, view.kind_label) == ("movie", "Films")
    assert view.record.candidate.title == "Dune"
    assert view.summary == "Paul Atreides goes to Arrakis."
    assert view.record.item_ids == ()


async def test_each_linked_record_says_whether_it_is_yours() -> None:
    """Alice's items show as hers, by kind; Bob's never do."""
    world = _World()
    await world.link(DUNE_ITEM, "films", "movie", "10")
    await world.link(VILLENEUVE_ITEM, "films", "person", "1")
    await world.link(uuid.uuid4(), "films", "person", "2", owner=BOB)
    # The same number as a film is not this person.
    await world.link(uuid.uuid4(), "films", "movie", "2")

    view = await world.page()

    assert view.record.item_ids == (DUNE_ITEM,)
    directors, sequels = view.groups
    assert (directors.key, directors.label, directors.kind_label) == (
        "directors",
        "Directed by",
        "People",
    )
    assert [r.item_ids for r in directors.records] == [(VILLENEUVE_ITEM,), ()]
    assert [r.item_ids for r in sequels.records] == [()]


async def test_each_group_names_the_types_that_take_its_kind() -> None:
    """A saved source on a type is what lets a linked record be added as that type."""
    world = _World()
    for owner, type_id, kind in [
        (ALICE, PERSON_TYPE, "person"),
        (ALICE, FILM_TYPE, "movie"),
        (BOB, uuid.uuid4(), "person"),
    ]:
        await world.repos.type_sources.replace_for_type(
            type_id,
            [TypeSource.create(owner.id, type_id, "films", kind, {})],
            owner_id=owner.id,
        )

    view = await world.page()

    assert view.type_ids == (FILM_TYPE,)
    assert [g.type_ids for g in view.groups] == [(PERSON_TYPE,), (FILM_TYPE,)]


async def test_pictures_come_from_every_source_your_item_is_matched_at() -> None:
    """The record's own picture, then the same thing's at another turned-on source."""
    world = _World()
    await world.link(DUNE_ITEM, "films", "movie", "10")
    await world.link(DUNE_ITEM, "books", "author", "A1")

    view = await world.page()

    assert [(p.provider, p.provider_label, p.image) for p in view.pictures] == [
        ("films", "Films DB", "10"),
        ("books", "Books DB", "A1"),
    ]


async def test_a_source_that_is_off_gives_no_picture() -> None:
    """A source turned off is never asked, even for a picture."""
    world = _World(enabled=("films",))
    await world.link(DUNE_ITEM, "films", "movie", "10")
    await world.link(DUNE_ITEM, "books", "author", "A1")

    view = await world.page()

    assert [p.provider for p in view.pictures] == ["films"]
    assert world.books.calls == 0


async def test_another_source_that_cannot_answer_leaves_its_picture_out() -> None:
    """A picture from elsewhere is a nicety: its source failing leaves the page be."""
    world = _World()
    await world.link(DUNE_ITEM, "films", "movie", "10")
    await world.link(DUNE_ITEM, "books", "author", "A1")

    async def down(kind: str, external_id: str) -> SourceRecord:
        raise ProviderUnavailableError("Books DB could not be reached.")

    world.books.record = down  # type: ignore[method-assign]

    view = await world.page()

    assert [p.provider for p in view.pictures] == ["films"]


async def test_a_source_that_is_off_or_a_kind_it_lacks_is_not_found() -> None:
    """Only a turned-on source's own kinds have pages."""
    with pytest.raises(NotFoundError):
        await _World(enabled=("books",)).page()
    with pytest.raises(NotFoundError):
        await _World().page(kind="author")


async def test_a_record_the_source_does_not_have_is_not_found() -> None:
    """The source's own not found comes through."""
    with pytest.raises(NotFoundError):
        await _World().page(external_id="99")


async def test_a_record_without_a_picture_has_none_and_others_types_do_not_count() -> (
    None
):
    """No picture is invented, and a type set up for another source takes nothing."""
    world = _World()
    await world.repos.type_sources.replace_for_type(
        FILM_TYPE,
        [TypeSource.create(ALICE.id, FILM_TYPE, "books", "author", {})],
        owner_id=ALICE.id,
    )

    view = await world.page(external_id="11")

    assert view.pictures == []
    assert view.type_ids == ()


async def test_pictures_from_elsewhere_stop_at_the_limit_and_skip_those_without_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each is a request to another source, so only a few are asked for."""
    monkeypatch.setattr(look_up_source_record, "MAX_OTHER_PICTURES", 2)
    world = _World()
    second = uuid.uuid4()
    third = uuid.uuid4()
    await world.link(DUNE_ITEM, "films", "movie", "10")
    await world.link(second, "films", "movie", "10")
    await world.link(third, "films", "movie", "10")
    # A2 has no picture, so it is asked for and left out; A3 is past the limit.
    world.books = InMemoryEnrichmentProvider(
        BOOKS,
        {
            "author": {
                "A1": ("Denis Villeneuve", {}),
                "A2": ("Someone", {}),
                "A3": ("Another", {}),
            }
        },
    )
    world.books.images["A1"] = ProviderImage(content_type="image/png", data=b"")
    world.books.images["A3"] = ProviderImage(content_type="image/png", data=b"")
    world.query = LookUpSourceRecord(
        world.repos,
        InMemoryAccessGuard(),
        ProviderRegistry([world.films, world.books]),
        InMemoryProviderSettings(["films", "books"]),
    )
    await world.link(DUNE_ITEM, "books", "author", "A2")
    await world.link(second, "books", "author", "A1")
    await world.link(third, "books", "author", "A3")

    view = await world.page()

    assert [(p.provider, p.external_id) for p in view.pictures] == [
        ("films", "10"),
        ("books", "A1"),
    ]
    assert world.books.calls == 2
