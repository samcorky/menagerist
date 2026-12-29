"""One review of an item against all of its type's sources."""

import uuid
from datetime import UTC, datetime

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
from app.modules.enrichment.adapters.platform.in_memory_item_pictures import (
    InMemoryItemPictures,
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
from app.modules.enrichment.application.read_all_sources import (
    SourceState,
    SourceStatus,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.application.review_all_sources import (
    AllSourcesReview,
    ReviewAllSources,
    ReviewAllSourcesQuery,
)
from app.modules.enrichment.domain.combined_review import Outcome
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderUnavailableError,
    SourceNotUsedError,
)
from app.modules.enrichment.domain.new_choices import NewChoice
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ForbiddenError
from app.shared_kernel.field_hash import value_hash
from app.shared_kernel.three_way import FieldStatus

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
FILM = TypeRef(id=uuid.uuid4(), slug="film", parent_id=None, field_keys=frozenset())
ITEM = uuid.uuid4()
VERSION = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
FIELDS = {
    "name": FieldInfo(kind=TargetKind.TEXT, label="Name"),
    "year": FieldInfo(kind=TargetKind.PARTIAL_DATE, label="Year"),
    "length": FieldInfo(kind=TargetKind.NUMBER, label="Length"),
}


class _Down(InMemoryEnrichmentProvider):
    async def fetch(self, kind: str, external_id: str) -> object:  # type: ignore[override]
        raise ProviderUnavailableError("The source could not be reached.")


def _provider(
    key: str,
    record: dict[str, object],
    *,
    storage_allowed: bool = True,
    cls: type[InMemoryEnrichmentProvider] = InMemoryEnrichmentProvider,
) -> InMemoryEnrichmentProvider:
    info = ProviderInfo(
        key=key,
        label=key.title(),
        attribution=f"From {key}",
        kinds=(RecordKind(key="movie", label="Movies"),),
        storage_allowed=storage_allowed,
    )
    return cls(info, {"movie": {f"{key}-1": ("The Matrix", record)}})


class _World:
    """Alice's film item, whose type uses the providers given, in that order."""

    def __init__(
        self,
        *providers: InMemoryEnrichmentProvider,
        enabled: tuple[str, ...] | None = None,
        used: tuple[str, ...] | None = None,
    ) -> None:
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
        )
        keys = tuple(p.info.key for p in providers)
        self.used = keys if used is None else used
        item_types = InMemoryItemTypes()
        item_types.add_type(ALICE.id, FILM)
        item_types.add_item(ALICE.id, ITEM, ItemType(type=FILM))
        items = self.items = InMemoryItemFields()
        items.add(
            ALICE.id,
            ITEM,
            ItemSnapshot(
                name="The Matrix",
                description=None,
                tags=[],
                attributes={},
                version=VERSION,
                fields=FIELDS,
            ),
        )
        self.use_case = ReviewAllSources(
            self.repos,
            InMemoryAccessGuard(),
            ProviderRegistry(providers),
            InMemoryProviderSettings(list(keys if enabled is None else enabled)),
            item_types,
            items,
            InMemoryItemPictures(),
        )

    async def set_up(self, *linked: str) -> None:
        await self.repos.type_sources.replace_for_type(
            FILM.id,
            [
                TypeSource.create(ALICE.id, FILM.id, key, "movie", {}, position)
                for position, key in enumerate(self.used)
            ],
            owner_id=ALICE.id,
        )
        for key in linked:
            await self.repos.links.add(
                EnrichmentLink.create(ALICE.id, ITEM, key, "movie", f"{key}-1", {})
            )

    async def review(
        self,
        actor: Actor = ALICE,
        records: dict[str, str] | None = None,
        mappings: dict[str, dict[str, str]] | None = None,
        providers: tuple[str, ...] | None = None,
        new_choices: list[NewChoice] | None = None,
        *,
        kept: bool = False,
    ) -> AllSourcesReview:
        return await self.use_case.handle(
            ReviewAllSourcesQuery(
                item_id=ITEM,
                providers=providers,
                records=records or {},
                mappings=mappings or {},
                new_choices=new_choices or [],
                kept=kept,
            ),
            actor,
        )


def _state(review: AllSourcesReview, provider: str) -> SourceState:
    return next(s for s in review.sources if s.provider == provider)


def test_reviewing_every_source_is_a_content_read() -> None:
    """It reads the item and writes nothing."""
    assert ReviewAllSources.access == Content(EnrichmentPermission.SOURCE_READ)


async def test_every_matched_source_is_read_and_compared() -> None:
    """In the type's order, which decides what is proposed."""
    world = _World(
        _provider("wiki", {"year": 1999, "length": 136}),
        _provider("films", {"year": "1999-03-31", "length": 150}),
    )
    await world.set_up("wiki", "films")

    review = await world.review()

    rows = {row.target: row for row in review.rows}
    assert (rows["year"].outcome, rows["year"].proposed) == (
        Outcome.AGREE,
        "1999-03-31",
    )
    assert (rows["length"].outcome, rows["length"].proposed) == (Outcome.DIFFER, 136)
    assert [(s.provider, s.status) for s in review.sources] == [
        ("wiki", SourceStatus.READ),
        ("films", SourceStatus.READ),
    ]
    wiki = _state(review, "wiki")
    assert (wiki.label, wiki.attribution, wiki.external_id, wiki.linked) == (
        "Wiki",
        "From wiki",
        "wiki-1",
        True,
    )
    assert review.version == VERSION
    assert review.fields["length"] == "Length"


async def test_a_source_ranked_for_a_field_gives_the_value_proposed() -> None:
    """The type order is the default; a rank puts another source first for a field."""
    world = _World(
        _provider("wiki", {"year": 1999, "length": 136}),
        _provider("films", {"year": "1999-03-31", "length": 150}),
    )
    await world.set_up("wiki", "films")
    await world.repos.type_sources.replace_for_type(
        FILM.id,
        [
            TypeSource.create(ALICE.id, FILM.id, "wiki", "movie", {}, 0),
            TypeSource.create(
                ALICE.id, FILM.id, "films", "movie", {}, 1, field_rank={"length": 0}
            ),
        ],
        owner_id=ALICE.id,
    )

    review = await world.review()

    rows = {row.target: row for row in review.rows}
    assert rows["length"].proposed == 150
    assert rows["length"].chosen_from == ("films",)
    assert rows["year"].chosen_from[0] == "films"


async def test_what_each_source_applied_before_counts() -> None:
    """A value its source gave and has since changed is ticked."""
    world = _World(_provider("wiki", {"name": "The Matrix (film)"}))
    await world.set_up()
    await world.repos.links.add(
        EnrichmentLink.create(
            ALICE.id,
            ITEM,
            "wiki",
            "movie",
            "wiki-1",
            {"name": value_hash("The Matrix")},
        )
    )

    (row,) = (await world.review()).rows

    assert (row.status, row.ticked) == (FieldStatus.SOURCE_CHANGED, True)


async def test_a_chosen_record_stands_in_for_a_match() -> None:
    """An unmatched source is read once the person picks a record."""
    world = _World(_provider("wiki", {"length": 136}))
    await world.set_up()

    unmatched = await world.review()
    chosen = await world.review(records={"wiki": "wiki-1"})

    assert _state(unmatched, "wiki").status is SourceStatus.NOT_MATCHED
    assert unmatched.rows == []
    state = _state(chosen, "wiki")
    assert (state.status, state.linked) == (SourceStatus.READ, False)
    assert [row.target for row in chosen.rows] == ["length"]


async def test_a_choice_of_target_applies_to_its_source_only() -> None:
    """Nothing is saved; the review is only asked differently."""
    world = _World(_provider("wiki", {"runtime": 136}))
    await world.set_up("wiki")

    before = await world.review()
    after = await world.review(mappings={"wiki": {"runtime": "length"}})

    assert [u.source_field for u in before.unmapped] == ["runtime"]
    assert [row.target for row in after.rows] == ["length"]


async def test_a_source_that_cannot_be_read_is_skipped_and_says_why() -> None:
    """The others are still compared."""
    world = _World(
        _provider("down", {}, cls=_Down),
        _provider("off", {"length": 1}),
        _provider("gone", {"length": 3}),
        _provider("wiki", {"length": 136}),
        enabled=("down", "gone", "wiki"),
        used=("down", "off", "gone", "wiki", "removed"),
    )
    await world.set_up("down", "off", "wiki")

    review = await world.review(records={"gone": "nothing-here"})

    assert {s.provider: s.status for s in review.sources} == {
        "down": SourceStatus.UNAVAILABLE,
        "off": SourceStatus.OFF,
        "gone": SourceStatus.UNAVAILABLE,
        "wiki": SourceStatus.READ,
        "removed": SourceStatus.OFF,
    }
    assert _state(review, "down").message == "The source could not be reached."
    assert _state(review, "wiki").message is None
    (row,) = review.rows
    assert (row.proposed, row.chosen_from) == (136, ("wiki",))


async def test_a_source_that_keeps_nothing_is_still_read_for_a_person_to_apply() -> (
    None
):
    """Its terms limit what Menagerist keeps by itself, not what a person copies in."""
    world = _World(_provider("parts", {"length": 2}, storage_allowed=False))
    await world.set_up("parts")

    review = await world.review()

    assert _state(review, "parts").status == SourceStatus.READ
    (row,) = review.rows
    assert (row.proposed, row.chosen_from) == (2, ("parts",))


async def test_what_is_kept_of_a_source_that_keeps_nothing_is_nothing() -> None:
    """Asked for kept copies alone, such a source has none to give."""
    world = _World(_provider("parts", {"length": 2}, storage_allowed=False))
    await world.set_up("parts")

    review = await world.review(kept=True)

    assert _state(review, "parts").status == SourceStatus.NOT_KEPT
    assert review.rows == []


async def test_a_record_for_a_source_the_type_does_not_use_is_refused() -> None:
    """A mistake in the request, not something to ignore."""
    world = _World(_provider("wiki", {}))
    await world.set_up()

    with pytest.raises(SourceNotUsedError):
        await world.review(records={"films": "m1"})


async def test_a_type_with_no_sources_has_nothing_to_review() -> None:
    """There is nobody to ask."""
    world = _World(_provider("wiki", {}), used=())
    await world.set_up()

    with pytest.raises(SourceNotUsedError):
        await world.review()


async def test_another_persons_item_is_not_found() -> None:
    """Someone else's item reveals nothing."""
    world = _World(_provider("wiki", {}))
    await world.set_up()

    with pytest.raises(ItemNotFoundError):
        await world.review(BOB)


async def test_a_review_can_be_of_some_of_the_sources_only() -> None:
    """The others are not read, nor listed; one the type does not use is refused."""
    films = _provider("films", {"year": "1999-03-31"})
    world = _World(_provider("wiki", {"year": 1999}), films)
    await world.set_up("wiki")

    review = await world.review(providers=("films",), records={"films": "films-1"})

    assert [s.provider for s in review.sources] == ["films"]
    assert [row.offers[0].provider for row in review.rows] == ["films"]
    with pytest.raises(SourceNotUsedError):
        await world.review(providers=("nope",))


async def test_without_permission_no_choice_is_added_to_a_types_field() -> None:
    """Changing a type needs the permission to, so asking for one is refused."""
    world = _World(_provider("wiki", {"genres": ["Sci-fi"]}))
    await world.set_up("wiki")
    world.items.add(
        ALICE.id,
        ITEM,
        ItemSnapshot(
            name="The Matrix",
            description=None,
            tags=[],
            attributes={},
            version=VERSION,
            fields={
                **FIELDS,
                "genres": FieldInfo(
                    kind=TargetKind.MULTI_CHOICE,
                    label="Genres",
                    options=("Action",),
                    addable=True,
                    own=False,
                ),
            },
        ),
    )
    world.items.edits_types = False

    with pytest.raises(ForbiddenError):
        await world.review(new_choices=[NewChoice(target="genres", value="Sci-fi")])
