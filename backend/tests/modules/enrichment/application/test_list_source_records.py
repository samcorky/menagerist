"""Paging through one source's records of one kind."""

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
from app.modules.enrichment.adapters.platform.in_memory_item_types import (
    InMemoryItemTypes,
)
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.list_source_records import (
    MAX_POSITION,
    MAX_RECORDS_PER_PAGE,
    ListSourceRecords,
    ListSourceRecordsQuery,
    SourceRecordsPage,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import NotFoundError, ValidationError
from app.shared_kernel.paging import Cursor, InvalidCursorError

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
ITEM = uuid.uuid4()


class _World:
    """A source with `count` things, numbered from 0, and the list over it."""

    def __init__(self, count: int, *, enabled: bool = True) -> None:
        info = ProviderInfo(
            key="many", label="Many", kinds=(RecordKind(key="thing", label="Things"),)
        )
        self.source = InMemoryEnrichmentProvider(
            info, {"thing": {str(n): (f"Thing {n}", {}) for n in range(count)}}
        )
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
        )
        self.list = ListSourceRecords(
            self.repos,
            InMemoryAccessGuard(),
            ProviderRegistry([self.source]),
            InMemoryProviderSettings(["many"] if enabled else []),
            InMemoryItemTypes(),
        )

    async def page(
        self,
        *,
        text: str = "thing",
        after: Cursor | None = None,
        limit: int = 3,
        kind: str = "thing",
        actor: Actor = ALICE,
    ) -> SourceRecordsPage:
        """One page, as `actor`."""
        return await self.list.handle(
            ListSourceRecordsQuery(
                provider="many", kind=kind, text=text, after=after, limit=limit
            ),
            actor,
        )


def _ids(page: SourceRecordsPage) -> list[str]:
    return [record.candidate.external_id for record in page.items]


def test_listing_a_sources_records_needs_permission_to_read_sources() -> None:
    """It reads outside records and the person's own links, and changes nothing."""
    assert ListSourceRecords.access == Content(EnrichmentPermission.SOURCE_READ)


async def test_the_first_page_points_at_the_next() -> None:
    """While the source has more, the page carries the cursor of the next."""
    page = await _World(10).page()

    assert _ids(page) == ["0", "1", "2"]
    assert page.next == Cursor.at_position(3)


async def test_the_next_page_follows_and_the_last_has_no_next() -> None:
    """The cursor resumes where the page ended, and the end says so."""
    world = _World(5)

    second = await world.page(after=Cursor.at_position(3))

    assert _ids(second) == ["3", "4"]
    assert second.next is None


async def test_a_page_says_which_of_the_persons_items_are_matched_to_each() -> None:
    """Alice sees her own matches, never Bob's."""
    world = _World(3)
    await world.repos.links.add(
        EnrichmentLink.create(ALICE.id, ITEM, "many", "thing", "1", {})
    )
    await world.repos.links.add(
        EnrichmentLink.create(BOB.id, uuid.uuid4(), "many", "thing", "2", {})
    )

    page = await world.page()

    by_id = {r.candidate.external_id: r.item_ids for r in page.items}
    assert by_id == {"0": (), "1": (ITEM,), "2": ()}


async def test_a_record_matched_at_another_source_says_which_item() -> None:
    """A shared id recognises an item matched through another source, once."""
    world = _World(3)
    world.source.identifiers = {"1": ("imdb:tt0133093",)}
    same = EnrichmentLink.create(ALICE.id, ITEM, "many", "thing", "1", {})
    same.know(["imdb:tt0133093"])
    await world.repos.links.add(same)
    other = uuid.uuid4()
    elsewhere = EnrichmentLink.create(ALICE.id, other, "films", "movie", "m1", {})
    elsewhere.know(["imdb:tt0133093"])
    await world.repos.links.add(elsewhere)

    page = await world.page()

    by_id = {r.candidate.external_id: r.item_ids for r in page.items}
    assert by_id == {"0": (), "1": (ITEM, other), "2": ()}


async def test_a_page_says_which_of_the_persons_types_take_the_kind() -> None:
    """So a record can be added to one; another person's types are not offered."""
    world = _World(3)
    film, other = uuid.uuid4(), uuid.uuid4()
    for owner, type_id in ((ALICE, film), (BOB, other)):
        await world.repos.type_sources.replace_for_type(
            type_id,
            [TypeSource.create(owner.id, type_id, "many", "thing", {}, position=0)],
            owner_id=owner.id,
        )

    page = await world.page()

    assert page.type_ids == (film,)


async def test_a_page_is_never_longer_than_one_source_page() -> None:
    """Each page is a request to an outside service, so its size is bounded."""
    page = await _World(MAX_RECORDS_PER_PAGE + 10).page(limit=500)

    assert len(page.items) == MAX_RECORDS_PER_PAGE


async def test_paging_stops_at_the_deepest_position() -> None:
    """Past that, a better search finds more than paging would."""
    world = _World(MAX_POSITION + 50)

    last = await world.page(after=Cursor.at_position(MAX_POSITION), limit=3)

    assert last.next is None
    with pytest.raises(ValidationError):
        await world.page(after=Cursor.at_position(MAX_POSITION + 1))


async def test_a_source_that_is_off_or_a_kind_it_lacks_is_not_found() -> None:
    """Only a turned-on source's own kinds can be paged."""
    with pytest.raises(NotFoundError):
        await _World(3, enabled=False).page()
    with pytest.raises(NotFoundError):
        await _World(3).page(kind="other")


async def test_blank_text_asks_nothing() -> None:
    """Blank is refused before the source is asked."""
    world = _World(3)

    with pytest.raises(ValidationError):
        await world.page(text="   ")
    assert world.source.calls == 0


async def test_a_cursor_from_another_list_is_refused() -> None:
    """A cursor that is not a source position cannot be resumed from."""
    with pytest.raises(InvalidCursorError):
        await _World(3).page(after=Cursor.after_id(uuid.uuid7()))


async def test_a_match_to_another_kind_with_the_same_number_is_not_this_record() -> (
    None
):
    """A source may number each kind on its own (TMDB's film 1 is not person 1)."""
    world = _World(3)
    await world.repos.links.add(
        EnrichmentLink.create(ALICE.id, ITEM, "many", "other", "1", {})
    )

    page = await world.page()

    assert {r.candidate.external_id: r.item_ids for r in page.items}["1"] == ()


async def test_an_item_holding_another_edition_is_named_apart_from_a_match() -> None:
    """Two editions of a work stay two records: the other is noted, never matched."""
    world = _World(3)
    world.source.identifiers["1"] = ("isbn:9780000000001", "olwork:OL1W")
    world.source.identifiers["2"] = ("isbn:9780000000002", "olwork:OL1W")
    exact = EnrichmentLink.create(ALICE.id, ITEM, "many", "thing", "1", {})
    exact.know(["isbn:9780000000001", "olwork:OL1W"])
    await world.repos.links.add(exact)
    bobs = EnrichmentLink.create(BOB.id, uuid.uuid4(), "many", "thing", "9", {})
    bobs.know(["olwork:OL1W"])
    await world.repos.links.add(bobs)

    page = await world.page()

    by_id = {r.candidate.external_id: r for r in page.items}
    assert (by_id["1"].item_ids, by_id["1"].edition_item_ids) == ((ITEM,), ())
    assert (by_id["2"].item_ids, by_id["2"].edition_item_ids) == ((), (ITEM,))
    assert (by_id["0"].item_ids, by_id["0"].edition_item_ids) == ((), ())
