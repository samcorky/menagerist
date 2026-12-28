"""Ruling a source record out for an item, and taking that back."""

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
from app.modules.enrichment.application.list_rejected_matches import (
    ListRejectedMatches,
    ListRejectedMatchesQuery,
)
from app.modules.enrichment.application.list_source_records import (
    ListSourceRecords,
    ListSourceRecordsQuery,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.purge_item_links import (
    PurgeItemLinks,
    PurgeItemLinksCommand,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.application.reject_match import (
    RejectMatch,
    RejectMatchCommand,
)
from app.modules.enrichment.application.restore_match import (
    RestoreMatch,
    RestoreMatchCommand,
)
from app.modules.enrichment.domain.errors import ItemNotFoundError, SourceNotUsedError
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content, System
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ConflictError, ValidationError
from app.shared_kernel.paging import Cursor

if TYPE_CHECKING:
    from app.modules.enrichment.adapters.providers.in_memory_provider import (
        InMemoryEnrichmentProvider,
    )

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
FILM = TypeRef(id=uuid.uuid4(), slug="film", parent_id=None, field_keys=frozenset())
ITEM = uuid.uuid4()
SCOPE = InMemoryAccessGuard().scope_for(ALICE)


class _World:
    def __init__(self, films: InMemoryEnrichmentProvider) -> None:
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
        registry = ProviderRegistry([films])
        settings = InMemoryProviderSettings(["films"])
        guard = InMemoryAccessGuard()
        uow = create_in_memory_enrichment_uow(self.repos)
        self.reject = RejectMatch(uow, guard, item_types)
        self.restore = RestoreMatch(uow, guard, item_types)
        self.list = ListRejectedMatches(self.repos, guard, item_types)
        self.search = ListSourceRecords(
            self.repos, guard, registry, settings, item_types
        )
        self.link = LinkItem(uow, guard, registry, settings, item_types)
        self.purge = PurgeItemLinks(uow, guard)

    async def set_up(self) -> None:
        await self.repos.type_sources.replace_for_type(
            FILM.id,
            [TypeSource.create(ALICE.id, FILM.id, "films", "movie", {})],
            owner_id=ALICE.id,
        )

    async def rule_out(self, external_id: str = "m2", title: str = "Reloaded") -> None:
        await self.reject.handle(
            RejectMatchCommand(
                item_id=ITEM,
                provider="films",
                external_id=external_id,
                title=title,
                detail="2003",
            ),
            ALICE,
        )


def test_the_permissions_split_reading_from_changing() -> None:
    """Listing reads; ruling out and taking back write; the purge is the system's."""
    assert ListRejectedMatches.access == Content(EnrichmentPermission.SOURCE_READ)
    assert RejectMatch.access == Content(EnrichmentPermission.SOURCE_WRITE)
    assert RestoreMatch.access == Content(EnrichmentPermission.SOURCE_WRITE)
    assert PurgeItemLinks.access == System()


async def test_a_rejection_is_kept_with_what_was_shown(
    films: InMemoryEnrichmentProvider,
) -> None:
    """The title, detail and kind are stored so the list needs no source."""
    world = _World(films)
    await world.set_up()

    await world.rule_out(title="  Reloaded  ")

    (kept,) = await world.list.handle(ListRejectedMatchesQuery(item_id=ITEM), ALICE)
    assert (kept.owner_id, kept.kind, kept.external_id) == (ALICE.id, "movie", "m2")
    assert (kept.title, kept.detail) == ("Reloaded", "2003")
    assert films.calls == 0


async def test_ruling_a_record_out_twice_keeps_the_first(
    films: InMemoryEnrichmentProvider,
) -> None:
    """The second request answers with the rejection already there."""
    world = _World(films)
    await world.set_up()

    await world.rule_out()
    await world.rule_out(title="Again")

    found = await world.list.handle(ListRejectedMatchesQuery(item_id=ITEM), ALICE)
    assert [r.title for r in found] == ["Reloaded"]


async def test_nothing_is_ruled_out_without_a_record_or_a_title(
    films: InMemoryEnrichmentProvider,
) -> None:
    """A blank id or title is a mistake."""
    world = _World(films)
    await world.set_up()

    with pytest.raises(ValidationError):
        await world.rule_out(external_id=" ")
    with pytest.raises(ValidationError):
        await world.rule_out(title=" ")


async def test_the_record_an_item_is_matched_to_cannot_be_ruled_out(
    films: InMemoryEnrichmentProvider,
) -> None:
    """It has to be unlinked first."""
    world = _World(films)
    await world.set_up()
    await world.link.handle(
        LinkItemCommand(item_id=ITEM, provider="films", external_id="m1"), ALICE
    )

    with pytest.raises(ConflictError):
        await world.rule_out("m1", "The Matrix")
    await world.rule_out("m2")


async def test_a_source_the_type_does_not_use_is_refused(
    films: InMemoryEnrichmentProvider,
) -> None:
    """There is no kind of record to rule out."""
    world = _World(films)

    with pytest.raises(SourceNotUsedError):
        await world.rule_out()


async def test_a_ruled_out_record_is_left_out_of_a_search(
    films: InMemoryEnrichmentProvider,
) -> None:
    """The person is not shown it again."""
    world = _World(films)
    await world.set_up()
    query = ListSourceRecordsQuery(
        item_id=ITEM, provider="films", kind="movie", text="matrix"
    )
    before = await world.search.handle(query, ALICE)

    await world.rule_out("m2")

    after = await world.search.handle(query, ALICE)
    assert {f.candidate.external_id for f in before.items} == {"m1", "m2"}
    assert [f.candidate.external_id for f in after.items] == ["m1"]


async def test_records_left_out_do_not_shorten_a_page_or_lose_their_place(
    films: InMemoryEnrichmentProvider,
) -> None:
    """A page fills from the records after it, and the next starts past them all."""
    many = type(films)(
        films.info, {"movie": {f"m{n}": (f"Matrix {n}", {}) for n in range(6)}}
    )
    world = _World(many)
    await world.set_up()
    await world.rule_out("m0", "Matrix 0")

    def page(after: Cursor | None = None) -> ListSourceRecordsQuery:
        return ListSourceRecordsQuery(
            item_id=ITEM,
            provider="films",
            kind="movie",
            text="matrix",
            limit=2,
            after=after,
        )

    first = await world.search.handle(page(), ALICE)
    second = await world.search.handle(page(first.next), ALICE)
    third = await world.search.handle(page(second.next), ALICE)

    assert [f.candidate.external_id for f in first.items] == ["m1", "m2"]
    assert [f.candidate.external_id for f in second.items] == ["m3", "m4"]
    assert [f.candidate.external_id for f in third.items] == ["m5"]
    assert third.next is None


async def test_a_page_with_every_record_left_out_still_points_at_the_next(
    films: InMemoryEnrichmentProvider,
) -> None:
    """The person can read on past a run of records ruled out for the item."""
    many = type(films)(
        films.info, {"movie": {f"m{n}": (f"Matrix {n}", {}) for n in range(5)}}
    )
    world = _World(many)
    await world.set_up()
    for n in range(3):
        await world.rule_out(f"m{n}", f"Matrix {n}")

    def page(after: Cursor | None = None) -> ListSourceRecordsQuery:
        return ListSourceRecordsQuery(
            item_id=ITEM,
            provider="films",
            kind="movie",
            text="matrix",
            limit=2,
            after=after,
        )

    empty = await world.search.handle(page(), ALICE)
    after = await world.search.handle(page(empty.next), ALICE)

    assert (empty.items, empty.next) == ([], Cursor.at_position(3))
    assert [f.candidate.external_id for f in after.items] == ["m3", "m4"]


async def test_taking_a_rejection_back_offers_the_record_again(
    films: InMemoryEnrichmentProvider,
) -> None:
    """Restoring is quiet when the rejection is already gone."""
    world = _World(films)
    await world.set_up()
    await world.rule_out("m2")
    (kept,) = await world.list.handle(ListRejectedMatchesQuery(item_id=ITEM), ALICE)
    command = RestoreMatchCommand(item_id=ITEM, rejection_id=kept.id)

    await world.restore.handle(command, ALICE)
    await world.restore.handle(command, ALICE)

    assert await world.list.handle(ListRejectedMatchesQuery(item_id=ITEM), ALICE) == []


async def test_choosing_a_ruled_out_record_takes_the_rejection_back(
    films: InMemoryEnrichmentProvider,
) -> None:
    """Linking it by hand is the person changing their mind."""
    world = _World(films)
    await world.set_up()
    await world.rule_out("m2")

    await world.link.handle(
        LinkItemCommand(item_id=ITEM, provider="films", external_id="m2"), ALICE
    )

    assert await world.list.handle(ListRejectedMatchesQuery(item_id=ITEM), ALICE) == []


async def test_an_item_that_cannot_be_seen_has_no_rejections_to_list_or_restore(
    films: InMemoryEnrichmentProvider,
) -> None:
    """Another person's item is as good as missing."""
    world = _World(films)
    await world.set_up()

    with pytest.raises(ItemNotFoundError):
        await world.list.handle(ListRejectedMatchesQuery(item_id=ITEM), BOB)
    with pytest.raises(ItemNotFoundError):
        await world.restore.handle(
            RestoreMatchCommand(item_id=ITEM, rejection_id=uuid.uuid4()), BOB
        )


async def test_purging_an_item_drops_its_rejections(
    films: InMemoryEnrichmentProvider,
) -> None:
    """Nothing outlives the item."""
    world = _World(films)
    await world.set_up()
    await world.rule_out()

    await world.purge.handle(PurgeItemLinksCommand(item_id=ITEM), ALICE)

    assert await world.repos.rejections.list_for_item(ITEM, scope=SCOPE) == []
