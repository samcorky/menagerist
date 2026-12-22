"""Previewing what a source would change on an item."""

import uuid
from dataclasses import replace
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
from app.modules.enrichment.application.review_item import (
    ReviewItem,
    ReviewItemQuery,
    ReviewResult,
)
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderDisabledError,
    ProviderUnavailableError,
    SourceNotUsedError,
)
from app.modules.enrichment.domain.new_choices import NewChoice
from app.modules.enrichment.domain.new_fields import NewField
from app.modules.enrichment.domain.provider import (
    ProviderInfo,
    RecordKind,
    RegionalRelease,
)
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ForbiddenError, NotFoundError, ValidationError
from app.shared_kernel.field_hash import value_hash
from app.shared_kernel.three_way import FieldStatus

if TYPE_CHECKING:
    from app.modules.enrichment.domain.review import ReviewRow

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
FILM = TypeRef(id=uuid.uuid4(), slug="film", parent_id=None, field_keys=frozenset())
ITEM = uuid.uuid4()
VERSION = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
FIELDS = {
    "name": FieldInfo(kind=TargetKind.TEXT, label="Name"),
    "description": FieldInfo(kind=TargetKind.LONGTEXT, label="Description"),
    "tags": FieldInfo(kind=TargetKind.TAGS, label="Tags"),
    "year": FieldInfo(kind=TargetKind.PARTIAL_DATE, label="Year"),
}
INFO = ProviderInfo(
    key="films",
    label="Film database",
    attribution="Data from the Film database",
    kinds=(RecordKind(key="movie", label="Movies"),),
)
RECORD = {
    "title": "The Matrix",
    "year": 1999,
    "genres": ["Sci-fi", "Action"],
    "plot": "A hacker learns the truth.",
}


def _provider(info: ProviderInfo = INFO) -> InMemoryEnrichmentProvider:
    return InMemoryEnrichmentProvider(
        info,
        {"movie": {"m1": ("The Matrix", RECORD), "m2": ("Reloaded", {"title": "R"})}},
    )


class _World:
    """The use case over in-memory adapters: Alice's film item, set up for `films`."""

    def __init__(
        self,
        provider: InMemoryEnrichmentProvider,
        *,
        enabled: bool = True,
        guard: InMemoryAccessGuard | None = None,
        name: str = "Matrix",
    ) -> None:
        self.provider = provider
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
        self.items = InMemoryItemFields()
        self.items.add(
            ALICE.id,
            ITEM,
            ItemSnapshot(
                name=name,
                description=None,
                tags=[],
                attributes={},
                version=VERSION,
                fields=FIELDS,
            ),
        )
        self.use_case = ReviewItem(
            self.repos,
            guard or InMemoryAccessGuard(),
            ProviderRegistry([provider]),
            InMemoryProviderSettings(["films"] if enabled else []),
            item_types,
            self.items,
        )

    async def set_up(self, mapping: dict[str, str] | None = None) -> None:
        await self.repos.type_sources.replace_for_type(
            FILM.id,
            [TypeSource.create(ALICE.id, FILM.id, "films", "movie", mapping or {})],
            owner_id=ALICE.id,
        )

    async def review(
        self,
        external_id: str | None = None,
        actor: Actor = ALICE,
        mapping: dict[str, str] | None = None,
        new_fields: list[NewField] | None = None,
        new_choices: list[NewChoice] | None = None,
    ) -> ReviewResult:
        return await self.use_case.handle(
            ReviewItemQuery(
                item_id=ITEM,
                provider="films",
                external_id=external_id,
                mapping=mapping or {},
                new_fields=new_fields or [],
                new_choices=new_choices or [],
            ),
            actor,
        )


def _row(rows: list[ReviewRow], source_field: str) -> ReviewRow:
    return next(r for r in rows if r.source_field == source_field)


def test_reviewing_reads_the_item_and_its_source() -> None:
    """Reading both is a content read."""
    assert ReviewItem.access == Content(EnrichmentPermission.SOURCE_READ)


async def test_a_linked_item_is_reviewed_from_its_stored_record() -> None:
    """It fetches by the stored id and never searches again."""
    world = _World(_provider())
    await world.set_up()
    link = EnrichmentLink.create(ALICE.id, ITEM, "films", "movie", "m1", {})
    await world.repos.links.add(link)

    review = await world.review()

    assert review.external_id == "m1"
    assert review.linked is True
    assert world.provider.calls == 1
    assert (_row(review.rows, "title").target, _row(review.rows, "year").target) == (
        "name",
        "year",
    )


async def test_a_chosen_record_is_reviewed_without_linking_the_item() -> None:
    """Choosing a record to look at is not the same as matching the item to it."""
    world = _World(_provider())
    await world.set_up()

    review = await world.review("m1")

    assert (review.external_id, review.linked) == ("m1", False)
    scope = InMemoryAccessGuard().scope_for(ALICE)
    assert await world.repos.links.list_for_item(ITEM, scope=scope) == []


async def test_the_review_says_what_the_item_would_gain() -> None:
    """The statuses, ticks and converted values the screen shows."""
    world = _World(_provider())
    await world.set_up()

    review = await world.review("m1")

    title = _row(review.rows, "title")
    assert (title.status, title.ticked) == (FieldStatus.CONFLICT, False)
    genres = _row(review.rows, "genres")
    assert genres.target is None
    year = _row(review.rows, "year")
    assert (year.converted, year.status, year.ticked) == ("1999", FieldStatus.NEW, True)


async def test_what_was_applied_before_tells_the_source_from_the_person() -> None:
    """The stored hashes are used for the record the item is matched to, not another."""
    world = _World(_provider(), name="The Matrix (1999 film)")
    await world.set_up()
    link = EnrichmentLink.create(
        ALICE.id, ITEM, "films", "movie", "m1", {"title": value_hash("The Matrix")}
    )
    await world.repos.links.add(link)

    review = await world.review()

    assert _row(review.rows, "title").status is FieldStatus.ITEM_EDITED

    other = await world.review("m2")
    assert _row(other.rows, "title").status is FieldStatus.CONFLICT


async def test_the_type_mapping_is_used_before_a_proposal() -> None:
    """What was chosen for the type decides where a field goes."""
    world = _World(_provider())
    await world.set_up({"plot": "description"})

    review = await world.review("m1")

    assert _row(review.rows, "plot").target == "description"


async def test_the_review_carries_the_attribution_and_the_items_version() -> None:
    """The screen credits the source and later applies against this version."""
    world = _World(_provider())
    await world.set_up()

    review = await world.review("m1")

    assert review.attribution == "Data from the Film database"
    assert review.version == VERSION
    assert review.can_apply is True


async def test_a_source_that_allows_no_storage_cannot_be_applied() -> None:
    """Its values can be looked at, but not written to the item."""
    info = ProviderInfo(
        key="films",
        label="Film database",
        storage_allowed=False,
        kinds=(RecordKind(key="movie", label="Movies"),),
    )
    world = _World(_provider(info))
    await world.set_up()

    review = await world.review("m1")

    assert review.can_apply is False


async def test_a_review_needs_a_record_to_look_at() -> None:
    """An unlinked item with no chosen record has nothing to review."""
    world = _World(_provider())
    await world.set_up()

    with pytest.raises(ValidationError):
        await world.review()
    assert world.provider.calls == 0


async def test_a_record_the_source_does_not_have_is_not_found() -> None:
    """Nothing is returned for an id the source cannot find."""
    world = _World(_provider())
    await world.set_up()

    with pytest.raises(NotFoundError):
        await world.review("nope")


async def test_a_source_that_is_off_or_not_used_by_the_type_is_refused() -> None:
    """Nothing is asked of a source that is off or that the type does not use."""
    off = _World(_provider(), enabled=False)
    await off.set_up()
    unused = _World(_provider())

    with pytest.raises(ProviderDisabledError):
        await off.review("m1")
    with pytest.raises(SourceNotUsedError):
        await unused.review("m1")
    assert off.provider.calls == unused.provider.calls == 0


async def test_a_source_that_is_down_passes_its_error_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The item is untouched and the error is the existing calm one."""
    world = _World(_provider())
    await world.set_up()

    async def down(kind: str, external_id: str) -> None:
        raise ProviderUnavailableError("down")

    monkeypatch.setattr(world.provider, "fetch", down)

    with pytest.raises(ProviderUnavailableError):
        await world.review("m1")


async def test_another_persons_item_is_not_found() -> None:
    """Bob learns nothing about Alice's items."""
    world = _World(_provider())
    await world.set_up()

    with pytest.raises(ItemNotFoundError):
        await world.review("m1", actor=BOB)
    assert world.provider.calls == 0


async def test_the_guard_runs_first() -> None:
    """Without the permission nothing is read."""
    world = _World(_provider(), guard=InMemoryAccessGuard(deny=True))

    with pytest.raises(ForbiddenError):
        await world.review("m1")


async def test_targets_the_person_chose_decide_where_a_field_goes_for_this_review() -> (
    None
):
    """A different target gives that target's converted value and status."""
    world = _World(_provider())
    await world.set_up({"plot": "description"})

    review = await world.review("m1", mapping={"plot": "name", "year": "description"})

    plot = _row(review.rows, "plot")
    assert (plot.target, plot.converted) == ("name", "A hacker learns the truth.")
    year = _row(review.rows, "year")
    assert (year.target, year.converted, year.status) == (
        "description",
        "1999",
        FieldStatus.NEW,
    )


async def test_choosing_targets_for_a_review_does_not_save_them() -> None:
    """Only an apply remembers where fields go."""
    world = _World(_provider())
    await world.set_up({"plot": "description"})

    await world.review("m1", mapping={"plot": "name"})

    scope = InMemoryAccessGuard().scope_for(ALICE)
    [source] = await world.repos.type_sources.list_for_type(FILM.id, scope=scope)
    assert source.mapping == {"plot": "description"}


async def test_the_matchs_own_choice_of_field_is_used() -> None:
    """Over the type's, as it is this item's."""
    world = _World(_provider())
    await world.set_up({"year": "name"})
    link = EnrichmentLink.create(ALICE.id, ITEM, "films", "movie", "m1", {})
    link.place({"year": "year"}, own={"year"})
    await world.repos.links.add(link)

    result = await world.review()

    assert _row(result.rows, "year").target == "year"


async def test_a_proposed_field_is_reviewed_as_if_the_item_had_it() -> None:
    """Nothing is written by looking."""
    world = _World(_provider())
    await world.set_up()
    when = NewField(key="released", label="Released", kind=TargetKind.PARTIAL_DATE)

    result = await world.review("m1", mapping={"year": "released"}, new_fields=[when])

    assert _row(result.rows, "year").target == "released"
    assert result.own_fields == ["released"]
    assert "released" in result.taken_keys
    item = await world.items.get(ITEM, scope=InMemoryAccessGuard().scope_for(ALICE))
    assert item is not None
    assert "released" not in item.fields


async def test_the_sources_names_for_its_fields_place_them() -> None:
    """A field named as the source says its own may be called takes it."""
    world = _World(_provider(replace(INFO, field_names={"plot": ("summary of it",)})))
    await world.set_up()
    world.items.add(
        ALICE.id,
        ITEM,
        ItemSnapshot(
            name="Matrix",
            description=None,
            tags=[],
            attributes={},
            version=VERSION,
            fields={
                **FIELDS,
                "story": FieldInfo(kind=TargetKind.LONGTEXT, label="Summary of it"),
            },
        ),
    )

    review = await world.review("m1")

    assert _row(review.rows, "plot").target == "story"


def _choosing(*, own: bool = False) -> ItemSnapshot:
    return ItemSnapshot(
        name="Matrix",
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
                own=own,
            ),
        },
    )


async def test_the_review_offers_new_choices_and_takes_the_ones_asked_for() -> None:
    """Asked for, a choice is read as though the field had it."""
    world = _World(_provider())
    await world.set_up()
    world.items.add(ALICE.id, ITEM, _choosing())

    before = await world.review("m1")
    after = await world.review(
        "m1", new_choices=[NewChoice(target="genres", value="Sci-fi")]
    )

    assert [o.value for o in before.choice_offers] == ["Sci-fi"]
    assert _row(after.rows, "genres").converted == ["Sci-fi", "Action"]
    assert after.choice_offers == []


async def test_without_permission_a_types_field_is_offered_no_choice() -> None:
    """Changing a type needs the permission to."""
    world = _World(_provider())
    await world.set_up()
    world.items.add(ALICE.id, ITEM, _choosing())
    world.items.edits_types = False

    assert (await world.review("m1")).choice_offers == []
    with pytest.raises(ForbiddenError):
        await world.review(
            "m1", new_choices=[NewChoice(target="genres", value="Sci-fi")]
        )


async def test_without_permission_an_items_own_field_still_gains_choices() -> None:
    """An own field changes only the item."""
    world = _World(_provider())
    await world.set_up()
    world.items.add(ALICE.id, ITEM, _choosing(own=True))
    world.items.edits_types = False

    review = await world.review(
        "m1", new_choices=[NewChoice(target="genres", value="Sci-fi")]
    )

    assert _row(review.rows, "genres").converted == ["Sci-fi", "Action"]


async def test_a_copys_region_decides_which_release_is_reviewed() -> None:
    """The record's date is the one for the region the item's field names."""
    provider = _provider()
    provider.releases["m1"] = (RegionalRelease(region="japan", date="1999-09-11"),)
    world = _World(provider)
    held = await world.items.get(ITEM, scope=ContentFilter(user_id=ALICE.id))
    assert held is not None
    fields = {**held.fields, "region": FieldInfo(label="Region", kind=TargetKind.TEXT)}
    world.items.add(
        ALICE.id,
        ITEM,
        replace(held, attributes={"region": "NTSC-J"}, fields=fields),
    )
    await world.set_up()

    found = await world.review("m1")

    assert _row(found.rows, "release_date").value == "1999-09-11"
