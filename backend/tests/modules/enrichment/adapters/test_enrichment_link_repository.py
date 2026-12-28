"""One contract for every enrichment link repository: in memory and Postgres."""

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from app.modules.enrichment.adapters.persistence import (
    in_memory_enrichment_link_repository as in_memory,
)
from app.modules.enrichment.adapters.persistence.enrichment_link_repository import (
    SqlAlchemyEnrichmentLinkRepository,
)
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.provider import EnrichedRecord
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ConflictError

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.enrichment.ports.enrichment_link_repository import (
        EnrichmentLinkRepository,
    )

ME, YOU = uuid.uuid4(), uuid.uuid4()
ITEM, OTHER_ITEM = uuid.uuid4(), uuid.uuid4()


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def repository(request: pytest.FixtureRequest) -> EnrichmentLinkRepository:
    """Each implementation, empty."""
    if request.param == "in_memory":
        return in_memory.InMemoryEnrichmentLinkRepository()
    session: AsyncSession = request.getfixturevalue("db_session")
    return SqlAlchemyEnrichmentLinkRepository(session)


def _link(
    owner: uuid.UUID = ME,
    item: uuid.UUID = ITEM,
    provider: str = "open_library",
    external_id: str = "OL1M",
) -> EnrichmentLink:
    return EnrichmentLink.create(
        owner, item, provider, "book", external_id, {"title": "h1"}
    )


async def test_a_link_is_read_back_for_its_item_and_provider(
    repository: EnrichmentLinkRepository,
) -> None:
    """Everything stored comes back, hashes included."""
    link = _link()
    await repository.add(link)

    found = await repository.get_for_item(
        ITEM, "open_library", scope=ContentFilter.of(ME)
    )

    assert found is not None
    assert (found.id, found.item_id, found.external_id) == (link.id, ITEM, "OL1M")
    assert (found.kind, found.fields) == ("book", {"title": "h1"})
    assert found.fetched_at == link.fetched_at


async def test_the_list_entries_a_source_gave_are_kept(
    repository: EnrichmentLinkRepository,
) -> None:
    """They are read back, and saving replaces them."""
    link = _link()
    await repository.add(link)
    link.remember({"aka": ["a", "b"]})
    await repository.save(link)

    (found,) = await repository.list_for_item(ITEM, scope=ContentFilter.of(ME))

    assert found.given == {"aka": ["a", "b"]}


async def test_an_item_has_one_link_per_provider(
    repository: EnrichmentLinkRepository,
) -> None:
    """A second link to the same source is a conflict; another source is fine."""
    await repository.add(_link())

    with pytest.raises(ConflictError):
        await repository.add(_link(external_id="OL2M"))
    await repository.add(_link(provider="tmdb", external_id="t1"))

    providers = [
        link.provider
        for link in await repository.list_for_item(ITEM, scope=ContentFilter.of(ME))
    ]
    assert providers == ["open_library", "tmdb"]


async def test_two_items_can_share_one_record(
    repository: EnrichmentLinkRepository,
) -> None:
    """Two copies of one book are two items matched to one record."""
    await repository.add(_link())
    await repository.add(_link(item=OTHER_ITEM))

    found = await repository.list_for_record(
        "open_library", "OL1M", scope=ContentFilter.of(ME)
    )

    assert {link.item_id for link in found} == {ITEM, OTHER_ITEM}


async def test_a_saved_change_is_kept(repository: EnrichmentLinkRepository) -> None:
    """A refetch that followed a merge replaces the id and the hashes."""
    link = _link()
    await repository.add(link)
    link.record_fetch("OL9M", {"title": "h2"})
    await repository.save(link)

    found = await repository.get_for_item(
        ITEM, "open_library", scope=ContentFilter.of(ME)
    )

    assert found is not None
    assert (found.external_id, found.fields) == ("OL9M", {"title": "h2"})


async def test_a_removed_link_is_gone_and_the_others_stay(
    repository: EnrichmentLinkRepository,
) -> None:
    """Unlinking deletes the one link."""
    gone, kept = _link(), _link(provider="tmdb", external_id="t1")
    await repository.add(gone)
    await repository.add(kept)

    await repository.remove(gone)

    scope = ContentFilter.of(ME)
    assert await repository.get_for_item(ITEM, "open_library", scope=scope) is None
    assert await repository.get_for_item(ITEM, "tmdb", scope=scope) is not None


async def test_one_persons_links_are_invisible_to_another(
    repository: EnrichmentLinkRepository,
) -> None:
    """Every read is scoped to the owner."""
    await repository.add(_link())
    yours = ContentFilter.of(YOU)

    assert await repository.get_for_item(ITEM, "open_library", scope=yours) is None
    assert await repository.list_for_item(ITEM, scope=yours) == []
    assert await repository.list_for_record("open_library", "OL1M", scope=yours) == []


async def test_two_people_can_each_link_the_same_item_id_and_provider(
    repository: EnrichmentLinkRepository,
) -> None:
    """Uniqueness is per owner."""
    await repository.add(_link(owner=ME))
    await repository.add(_link(owner=YOU))

    assert (
        len(await repository.list_for_item(ITEM, scope=ContentFilter.everyone())) == 2
    )


async def test_purging_an_item_removes_every_persons_links_to_it_and_no_others(
    repository: EnrichmentLinkRepository,
) -> None:
    """A purged item takes all its links, wherever from; other items keep theirs."""
    await repository.add(_link(owner=ME, provider="open_library"))
    await repository.add(_link(owner=ME, provider="tmdb"))
    await repository.add(_link(owner=YOU, provider="open_library"))
    await repository.add(_link(owner=ME, item=OTHER_ITEM))

    await repository.purge_for_item(ITEM)

    everyone = ContentFilter.everyone()
    assert await repository.list_for_item(ITEM, scope=everyone) == []
    assert len(await repository.list_for_item(OTHER_ITEM, scope=everyone)) == 1


async def test_several_records_are_read_in_one_go_and_only_for_the_owner(
    repository: EnrichmentLinkRepository,
) -> None:
    """Each record maps to its items; one with none is absent; no one else is seen."""
    await repository.add(_link(external_id="OL1M"))
    await repository.add(_link(item=OTHER_ITEM, external_id="OL1M"))
    await repository.add(_link(item=uuid.uuid4(), external_id="OL2M"))
    await repository.add(_link(owner=YOU, item=uuid.uuid4(), external_id="OL3M"))
    await repository.add(_link(item=uuid.uuid4(), provider="films", external_id="OL1M"))

    found = await repository.list_for_records(
        "open_library", ["OL1M", "OL2M", "OL3M", "OL4M"], scope=ContentFilter.of(ME)
    )

    assert set(found) == {"OL1M", "OL2M"}
    assert {link.item_id for link in found["OL1M"]} == {ITEM, OTHER_ITEM}
    assert all(
        link.provider == "open_library" for links in found.values() for link in links
    )


async def test_asking_for_no_records_reads_nothing(
    repository: EnrichmentLinkRepository,
) -> None:
    """An empty list gives an empty answer."""
    await repository.add(_link())

    assert (
        await repository.list_for_records(
            "open_library", [], scope=ContentFilter.of(ME)
        )
        == {}
    )


async def test_a_links_shared_identifiers_are_kept(
    repository: EnrichmentLinkRepository,
) -> None:
    """Saved with the link and read back in the same order."""
    link = _link()
    link.know(["isbn:9780441172719", "wikidata:Q190192"])
    await repository.add(link)

    stored = await repository.get_for_item(
        ITEM, "open_library", scope=ContentFilter.of(ME)
    )

    assert stored is not None
    assert stored.identifiers == ("isbn:9780441172719", "wikidata:Q190192")


async def test_links_are_found_by_any_identifier_they_share_and_only_the_owners(
    repository: EnrichmentLinkRepository,
) -> None:
    """The same thing at another source finds the items matched to it anywhere."""
    book = _link()
    book.know(["isbn:9780441172719", "wikidata:Q190192"])
    film = _link(item=OTHER_ITEM, provider="tmdb", external_id="438631")
    film.know(["imdb:tt1160419", "wikidata:Q190192"])
    theirs = _link(owner=YOU, item=uuid.uuid4(), external_id="OL9M")
    theirs.know(["wikidata:Q190192"])
    for link in (book, film, theirs):
        await repository.add(link)

    found = await repository.list_for_identifiers(
        ["wikidata:Q190192", "imdb:tt0000001"], scope=ContentFilter.of(ME)
    )

    assert set(found) == {"wikidata:Q190192"}
    assert {link.item_id for link in found["wikidata:Q190192"]} == {ITEM, OTHER_ITEM}
    assert await repository.list_for_identifiers([], scope=ContentFilter.of(ME)) == {}


async def test_where_the_items_own_fields_take_a_sources_values_is_kept(
    repository: EnrichmentLinkRepository,
) -> None:
    """It is read back, and saving replaces it."""
    link = _link()
    await repository.add(link)
    link.place({"authors": "writer"}, own={"writer"})
    await repository.save(link)

    (found,) = await repository.list_for_item(ITEM, scope=ContentFilter.of(ME))

    assert found.own_mapping == {"authors": "writer"}


async def test_a_links_picture_is_kept(repository: EnrichmentLinkRepository) -> None:
    """Saved with the link, read back, and forgotten when the record has none."""
    link = _link()
    link.see_picture("poster.jpg")
    await repository.add(link)
    scope = ContentFilter.of(ME)

    stored = await repository.get_for_item(ITEM, "open_library", scope=scope)
    assert stored is not None
    assert stored.image == "poster.jpg"

    stored.see_picture(None)
    await repository.save(stored)
    again = await repository.get_for_item(ITEM, "open_library", scope=scope)
    assert again is not None
    assert again.image is None


async def test_the_links_with_a_picture_are_read_for_several_items_at_once(
    repository: EnrichmentLinkRepository,
) -> None:
    """Only links that offer a picture, by item, in provider order, for the owner."""
    other = uuid.uuid4()
    bare = uuid.uuid4()
    pictured = _link(provider="tmdb", external_id="1")
    pictured.see_picture("p.jpg")
    second = _link(provider="open_library", external_id="2")
    second.see_picture("77")
    elsewhere = _link(item=other, provider="tmdb", external_id="3")
    elsewhere.see_picture("o.jpg")
    for link in (
        pictured,
        second,
        elsewhere,
        _link(item=bare, provider="tmdb", external_id="4"),
    ):
        await repository.add(link)

    mine = await repository.list_pictured(
        [ITEM, other, bare], scope=ContentFilter.of(ME)
    )
    yours = await repository.list_pictured([ITEM], scope=ContentFilter.of(YOU))

    assert {k: [(x.provider, x.image) for x in v] for k, v in mine.items()} == {
        ITEM: [("open_library", "77"), ("tmdb", "p.jpg")],
        other: [("tmdb", "o.jpg")],
    }
    assert yours == {}
    assert await repository.list_pictured([], scope=ContentFilter.of(ME)) == {}


async def test_the_linked_items_are_listed_once_each_with_their_owner(
    repository: EnrichmentLinkRepository,
) -> None:
    """An item with two links appears once; every owner's items are there."""
    first, second = sorted([uuid.uuid7(), uuid.uuid7()])
    await repository.add(_link(ME, second, "open_library", "a"))
    await repository.add(_link(ME, second, "wikidata", "b"))
    await repository.add(_link(YOU, first, "open_library", "c"))

    found = await repository.list_linked_items(scope=ContentFilter.everyone())

    assert found == [(YOU, first), (ME, second)]


async def test_the_linked_items_are_listed_only_within_the_scope(
    repository: EnrichmentLinkRepository,
) -> None:
    """A person's scope shows none of another's."""
    await repository.add(_link(ME, ITEM))
    await repository.add(_link(YOU, OTHER_ITEM))

    found = await repository.list_linked_items(scope=ContentFilter.of(ME))

    assert found == [(ME, ITEM)]


async def test_the_record_a_source_gave_is_kept_and_read_back(
    repository: EnrichmentLinkRepository,
) -> None:
    """Every part of it comes back, the time it was read included."""
    link = _link()
    record = EnrichedRecord(
        external_id="OL1M",
        kind="book",
        fields={"title": "Dune", "subjects": ["sf"]},
        identifiers=("isbn:9780441013593",),
        read_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
    )
    link.keep(record)
    await repository.add(link)

    found = await repository.get_for_item(
        ITEM, "open_library", scope=ContentFilter.of(ME)
    )

    assert found is not None
    assert found.kept == record


async def test_records_read_too_long_ago_are_forgotten_for_one_source_only(
    repository: EnrichmentLinkRepository,
) -> None:
    """Older ones go, on everyone's links; newer ones and other sources stay."""
    old, new = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC)
    links = [
        _link(ME, ITEM, "tmdb", "1"),
        _link(YOU, OTHER_ITEM, "tmdb", "1"),
        _link(ME, OTHER_ITEM, "tmdb", "2"),
        _link(ME, ITEM, "open_library", "OL1M"),
    ]
    for link, read_at in zip(links, (old, old, new, old), strict=True):
        link.keep(
            EnrichedRecord(
                external_id=link.external_id, kind="book", fields={}, read_at=read_at
            )
        )
        await repository.add(link)

    gone = await repository.forget_kept_before("tmdb", datetime(2026, 6, 1, tzinfo=UTC))

    assert gone == 2
    kept = {
        (link.owner_id, link.item_id, link.provider): link.kept is not None
        for owner in (ME, YOU)
        for link in await repository.list_for_item(ITEM, scope=ContentFilter.of(owner))
        + await repository.list_for_item(OTHER_ITEM, scope=ContentFilter.of(owner))
    }
    assert kept == {
        (ME, ITEM, "tmdb"): False,
        (YOU, OTHER_ITEM, "tmdb"): False,
        (ME, OTHER_ITEM, "tmdb"): True,
        (ME, ITEM, "open_library"): True,
    }
