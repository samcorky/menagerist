"""A scan finds where a person has several of a hub's works but not all of them."""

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
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    create_in_memory_enrichment_uow,
)
from app.modules.enrichment.adapters.platform.in_memory_item_connections import (
    InMemoryItemConnections,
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
from app.modules.enrichment.application.scan_item_for_gaps import (
    ItemScanOutcome,
    ScanItemForGaps,
    ScanItemForGapsCommand,
)
from app.modules.enrichment.domain.collection_finding import (
    GROUP_CAP,
    CollectionFinding,
    CollectionFindingKind,
)
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.modules.enrichment.domain.provider import (
    Candidate,
    ProviderInfo,
    RecordKind,
    RelatedRecords,
    SourceRecord,
)
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
FILM = TypeRef(id=uuid.uuid4(), slug="film", parent_id=None, field_keys=frozenset())
TMDB = ProviderInfo(
    key="tmdb",
    label="TMDB",
    kinds=(
        RecordKind(key="movie", label="Films"),
        RecordKind(key="collection", label="Collections"),
        RecordKind(key="person", label="People"),
    ),
)
MATRIX = [("m1", "The Matrix"), ("m2", "Reloaded"), ("m3", "Revolutions"), ("m4", "R")]


class _Provider(InMemoryEnrichmentProvider):
    """A source that can be made busy or unavailable for one record."""

    def __init__(
        self, records: dict[str, dict[str, tuple[str, dict[str, object]]]]
    ) -> None:
        super().__init__(TMDB, records)
        self.fails: dict[str, Exception] = {}

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Raise the scripted failure for the record, if any."""
        if external_id in self.fails:
            raise self.fails[external_id]
        return await super().record(kind, external_id)


def _films(*pairs: tuple[str, str]) -> RelatedRecords:
    return RelatedRecords(
        key="films",
        label="Films",
        kind="movie",
        records=tuple(Candidate(external_id=i, title=t) for i, t in pairs),
    )


class _World:
    """Alice's film item matched to Matrix film m1, in a collection of four films."""

    def __init__(self) -> None:
        self.tmdb = _Provider(
            {
                "movie": {i: (t, {}) for i, t in MATRIX},
                "collection": {"c1": ("The Matrix Collection", {})},
                "person": {
                    "p1": ("Lana Wachowski", {}),
                    "p2": ("Keanu Reeves", {}),
                    "p3": ("Carrie-Anne Moss", {}),
                },
            }
        )
        self.tmdb.related["m1"] = (
            RelatedRecords(
                key="collection",
                label="Part of",
                kind="collection",
                records=(Candidate(external_id="c1", title="The Matrix Collection"),),
            ),
            RelatedRecords(
                key="cast",
                label="Cast",
                kind="person",
                records=(
                    Candidate(external_id="p1", title="Lana Wachowski"),
                    Candidate(external_id="p2", title="Keanu Reeves"),
                    Candidate(external_id="p3", title="Carrie-Anne Moss"),
                ),
            ),
        )
        self.tmdb.related["c1"] = (_films(*MATRIX),)
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
        )
        self.items: dict[str, uuid.UUID] = {}
        self.types = InMemoryItemTypes()
        self.connections = InMemoryItemConnections()
        self.types.add_type(ALICE.id, FILM)
        self.use_case = ScanItemForGaps(
            create_in_memory_enrichment_uow(self.repos),
            InMemoryAccessGuard(),
            ProviderRegistry([self.tmdb]),
            InMemoryProviderSettings(["tmdb"]),
            self.types,
            self.connections,
        )

    async def own(self, record: str, *, owner: Actor = ALICE) -> uuid.UUID:
        """The person has an item matched to a film of the source."""
        item = uuid.uuid4()
        self.types.add_item(owner.id, item, ItemType(type=FILM))
        await self.repos.links.add(
            EnrichmentLink.create(owner.id, item, "tmdb", "movie", record, {})
        )
        self.items[record] = item
        return item

    async def person(self, record: str, *, owner: Actor = ALICE) -> uuid.UUID:
        """The person has an item matched to a person of the source."""
        item = uuid.uuid4()
        self.types.add_item(owner.id, item, ItemType(type=FILM))
        await self.repos.links.add(
            EnrichmentLink.create(owner.id, item, "tmdb", "person", record, {})
        )
        return item

    async def scan(self, item: uuid.UUID, actor: Actor = ALICE) -> ItemScanOutcome:
        return await self.use_case.handle(ScanItemForGapsCommand(item_id=item), actor)

    async def findings(
        self, *, dismissed: bool = False, scope: Actor = ALICE
    ) -> list[CollectionFinding]:
        return await self.repos.findings.list_all(
            dismissed=dismissed, scope=ContentFilter.of(scope.id)
        )


def test_scanning_needs_permission_to_write_sources() -> None:
    """It keeps findings, though it changes none of the person's own things."""
    assert ScanItemForGaps.access == Content(EnrichmentPermission.SOURCE_WRITE)


async def test_owning_some_of_a_collection_is_a_gap_naming_what_is_missing() -> None:
    """Two of four films: the other two are listed, the two owned are not."""
    world = _World()
    first = await world.own("m1")
    second = await world.own("m2")

    outcome = await world.scan(first)

    assert outcome == ItemScanOutcome(item_id=first, found=1)
    [gap] = await world.findings()
    assert (gap.hub_kind, gap.hub_id, gap.hub_title) == (
        "collection",
        "c1",
        "The Matrix Collection",
    )
    assert (gap.group_label, gap.work_kind) == ("Films", "movie")
    assert (gap.have, gap.total, gap.at_least) == (2, 4, False)
    assert [m.title for m in gap.missing] == ["Revolutions", "R"]
    assert set(gap.owned_item_ids) == {first, second}
    assert gap.owner_id == ALICE.id


async def test_one_film_of_a_collection_is_not_worth_a_finding() -> None:
    """Owning a single work says nothing about what the person collects."""
    world = _World()
    only = await world.own("m1")

    assert (await world.scan(only)).found == 0
    assert await world.findings() == []


async def test_the_whole_collection_is_no_gap_and_closes_an_earlier_one() -> None:
    """Completing a collection removes the finding that named what was missing."""
    world = _World()
    first = await world.own("m1")
    await world.own("m2")
    await world.scan(first)
    assert len(await world.findings()) == 1

    await world.own("m3")
    await world.own("m4")
    assert (await world.scan(first)).found == 0
    assert await world.findings() == []


async def test_scanning_again_refreshes_the_finding_and_keeps_a_dismissal() -> None:
    """A person's dismissal outlasts the scan that would have found it again."""
    world = _World()
    first = await world.own("m1")
    await world.own("m2")
    await world.scan(first)
    [gap] = await world.findings()
    gap.dismiss(gap.created_at)
    await world.repos.findings.save(gap)

    await world.own("m3")
    await world.scan(first)

    assert await world.findings() == []
    [kept] = await world.findings(dismissed=True)
    assert (kept.id, kept.have, kept.is_dismissed) == (gap.id, 3, True)


async def test_a_record_that_is_only_cast_is_not_a_hub() -> None:
    """Cast lists are not scanned for gaps: nobody collects every actor."""
    world = _World()
    first = await world.own("m1")
    await world.own("m2")
    await world.scan(first)

    assert {f.hub_kind for f in await world.findings()} == {"collection"}


async def test_another_edition_counts_as_having_the_work() -> None:
    """A work the person has under another edition is not reported missing."""
    world = _World()
    first = await world.own("m1")
    await world.own("m2")
    group = world.tmdb.related["c1"][0]
    world.tmdb.related["c1"] = (
        RelatedRecords(
            key=group.key,
            label=group.label,
            kind=group.kind,
            records=tuple(
                Candidate(
                    external_id=c.external_id,
                    title=c.title,
                    identifiers=("olwork:OW3",) if c.external_id == "m3" else (),
                )
                for c in group.records
            ),
        ),
    )
    other = uuid.uuid4()
    world.types.add_item(ALICE.id, other, ItemType(type=FILM))
    link = EnrichmentLink.create(ALICE.id, other, "tmdb", "movie", "elsewhere", {})
    link.know(("olwork:OW3",))
    await world.repos.links.add(link)

    await world.scan(first)

    [gap] = await world.findings()
    assert (gap.have, [m.title for m in gap.missing]) == (3, ["R"])


async def test_a_group_the_source_cuts_short_may_have_more() -> None:
    """With a full page and no stated total, the total is only a lower bound."""
    world = _World()
    first = await world.own("m1")
    await world.own("m2")
    many = [(f"x{n}", f"Film {n}") for n in range(GROUP_CAP - 2)]
    world.tmdb.related["c1"] = (_films(*MATRIX[:2], *many),)

    await world.scan(first)

    [gap] = await world.findings()
    assert (gap.total, gap.at_least) == (GROUP_CAP, True)


async def test_a_declared_total_is_used_when_the_source_lists_only_the_first() -> None:
    """A source that says how many it has gives that, not how many it showed."""
    world = _World()
    first = await world.own("m1")
    await world.own("m2")
    world.tmdb.related["c1"] = (
        RelatedRecords(
            key="films",
            label="Films",
            kind="movie",
            records=tuple(Candidate(external_id=i, title=t) for i, t in MATRIX[:3]),
            total=30,
        ),
    )

    await world.scan(first)

    [gap] = await world.findings()
    assert (gap.total, gap.at_least) == (30, False)


async def test_a_hub_that_lists_no_works_of_the_kind_is_left_alone() -> None:
    """A collection page with only people on it says nothing about films."""
    world = _World()
    first = await world.own("m1")
    await world.own("m2")
    world.tmdb.related["c1"] = (
        RelatedRecords(key="cast", label="Cast", kind="person", records=()),
    )

    assert (await world.scan(first)).found == 0


async def test_a_busy_source_asks_for_a_wait_and_keeps_what_came_before() -> None:
    """The worker pauses for the seconds named, then scans the item again."""
    world = _World()
    first = await world.own("m1")
    await world.own("m2")
    world.tmdb.fails["c1"] = ProviderBusyError("Busy.", retry_after=7)

    outcome = await world.scan(first)

    assert (outcome.wait, outcome.found) == (7, 0)
    assert outcome.failed == (("tmdb", "Busy."),)


async def test_a_busy_source_with_no_stated_wait_is_given_a_second() -> None:
    """The worker is always told how long to leave it."""
    world = _World()
    first = await world.own("m1")
    world.tmdb.fails["m1"] = ProviderBusyError("Busy.")

    assert (await world.scan(first)).wait == 1


async def test_a_source_that_cannot_be_read_is_reported_and_the_rest_go_on() -> None:
    """An unreachable source is named; another item is still scanned."""
    world = _World()
    first = await world.own("m1")
    second = await world.own("m2")
    world.tmdb.related["m2"] = world.tmdb.related["m1"]
    world.tmdb.fails["m1"] = ProviderUnavailableError("Down.")

    outcome = await world.scan(first)

    assert (outcome.found, outcome.failed) == (0, (("tmdb", "Down."),))
    assert (await world.scan(second)).found == 1


async def test_a_match_at_a_source_turned_off_is_skipped() -> None:
    """Only sources that are on are asked."""
    world = _World()
    first = await world.own("m1")
    await world.own("m2")
    world.use_case._settings = InMemoryProviderSettings([])

    assert await world.scan(first) == ItemScanOutcome(item_id=first)


async def test_an_item_that_cannot_be_seen_is_not_found() -> None:
    """Another person's item looks the same as one that is not there."""
    world = _World()
    bobs = await world.own("m1", owner=BOB)

    with pytest.raises(ItemNotFoundError):
        await world.scan(bobs)


async def test_a_scan_counts_only_the_scanning_persons_own_items() -> None:
    """Bob owning the rest of the collection does not make it Alice's."""
    world = _World()
    first = await world.own("m1")
    await world.own("m2", owner=BOB)

    assert (await world.scan(first)).found == 0
    assert await world.findings(scope=BOB) == []


async def _connection_findings(world: _World, *, dismissed: bool = False) -> list:  # type: ignore[type-arg]
    return [
        f
        for f in await world.findings(dismissed=dismissed)
        if f.kind is CollectionFindingKind.CONNECTION
    ]


async def test_several_owned_people_in_a_film_are_a_connection_to_make() -> None:
    """Two of the cast are the person's own and neither is connected to the film."""
    world = _World()
    film = await world.own("m1")
    keanu = await world.person("p2")
    carrie = await world.person("p3")

    outcome = await world.scan(film)

    assert outcome.found == 1
    [finding] = await _connection_findings(world)
    assert (finding.item_id, finding.hub_kind, finding.hub_id) == (film, "movie", "m1")
    assert (finding.hub_title, finding.group_label, finding.work_kind) == (
        "The Matrix",
        "Cast",
        "cast",
    )
    assert (finding.have, finding.total) == (2, 2)
    assert set(finding.owned_item_ids) == {keanu, carrie}
    assert sorted(m.title for m in finding.missing) == [
        "Carrie-Anne Moss",
        "Keanu Reeves",
    ]


async def test_one_owned_person_in_a_film_is_not_worth_a_finding() -> None:
    """A single actor says nothing; it takes several to suggest a pattern."""
    world = _World()
    film = await world.own("m1")
    await world.person("p2")

    assert (await world.scan(film)).found == 0
    assert await _connection_findings(world) == []


async def test_people_already_connected_are_left_out_and_all_closes_it() -> None:
    """Only the unconnected are named; connecting every one removes the finding."""
    world = _World()
    film = await world.own("m1")
    keanu = await world.person("p2")
    carrie = await world.person("p3")
    lana = await world.person("p1")
    world.connections.connect(film, keanu)

    await world.scan(film)
    [finding] = await _connection_findings(world)
    assert (finding.have, finding.total) == (2, 3)
    assert set(finding.owned_item_ids) == {carrie, lana}

    world.connections.connect(carrie, film)
    world.connections.connect(film, lana)
    assert (await world.scan(film)).found == 0
    assert await _connection_findings(world) == []


async def test_a_connection_finding_is_refreshed_and_keeps_a_dismissal() -> None:
    """A later scan updates the people, not the person's decision."""
    world = _World()
    film = await world.own("m1")
    await world.person("p2")
    await world.person("p3")
    await world.scan(film)
    [finding] = await _connection_findings(world)
    finding.dismiss(finding.created_at)
    await world.repos.findings.save(finding)

    await world.person("p1")
    await world.scan(film)

    [kept] = await _connection_findings(world, dismissed=True)
    assert (kept.id, kept.have, kept.is_dismissed) == (finding.id, 3, True)


async def test_another_persons_people_are_not_counted() -> None:
    """Only the people the scanned person has are named."""
    world = _World()
    film = await world.own("m1")
    await world.person("p2")
    await world.person("p3", owner=BOB)

    assert (await world.scan(film)).found == 0
