"""Writing the choices made in one review of all of an item's sources."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
import time_machine

from app.modules.enrichment.adapters.persistence.in_memory_collection_finding_repository import (  # noqa: E501
    InMemoryCollectionFindingRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_link_repository import (  # noqa: E501
    InMemoryEnrichmentLinkRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_run_repository import (  # noqa: E501
    InMemoryEnrichmentRunRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_link_history import (
    InMemoryLinkHistory,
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
from app.modules.enrichment.application.apply_all_sources import (
    AcceptedPicture,
    AcceptedValue,
    ApplyAllSources,
    ApplyAllSourcesCommand,
    ApplyAllSourcesResult,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.read_all_sources import SourceStatus
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.application.review_all_sources import (
    AllSourcesReview,
    ReviewAllSources,
    ReviewAllSourcesQuery,
)
from app.modules.enrichment.application.save_source_picture import SaveSourcePicture
from app.modules.enrichment.application.take_back_field import (
    TakeBackField,
    TakeBackFieldCommand,
    TakeBackResult,
)
from app.modules.enrichment.domain.combined_review import entry_key
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    LinkNotFoundError,
    NothingToTakeBackError,
)
from app.modules.enrichment.domain.link_history import LinkAction, LinkChange, Origin
from app.modules.enrichment.domain.new_fields import NewField
from app.modules.enrichment.domain.provider import (
    ProviderImage,
    ProviderInfo,
    RecordKind,
)
from app.modules.enrichment.domain.review import FieldInfo, ItemChanges, ItemSnapshot
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import StaleVersionError, ValidationError
from app.shared_kernel.field_hash import value_hash

if TYPE_CHECKING:
    from app.modules.enrichment.domain.enrichment_link import EnrichmentLink

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
FILM = TypeRef(id=uuid.uuid4(), slug="film", parent_id=None, field_keys=frozenset())
ITEM = uuid.uuid4()
VERSION = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
FIELDS = {
    "name": FieldInfo(kind=TargetKind.TEXT, label="Name"),
    "tags": FieldInfo(kind=TargetKind.TAGS, label="Tags"),
    "year": FieldInfo(kind=TargetKind.PARTIAL_DATE, label="Year"),
    "length": FieldInfo(kind=TargetKind.NUMBER, label="Length"),
    "aka": FieldInfo(
        kind=TargetKind.MULTI_CHOICE,
        label="Also known as",
        options=("Matrix", "The One", "MTRX", "Mine"),
    ),
}
WIKI = {"year": 1999, "length": 136, "aka": ["Matrix", "The One"]}
FILMS = {"year": "1999-03-31", "length": 150, "aka": ["matrix", "MTRX"]}


def _provider(
    key: str,
    record: dict[str, object],
    *,
    saveable: bool = False,
    keep_for: timedelta | None = None,
) -> InMemoryEnrichmentProvider:
    info = ProviderInfo(
        key=key,
        label=key.title(),
        kinds=(RecordKind(key="movie", label="Movies"),),
        pictures_saveable=saveable,
        keep_values_for=keep_for,
    )
    provider = InMemoryEnrichmentProvider(info, {"movie": {f"{key}-1": ("M", record)}})
    # The record's own id is its picture's reference, saveable by itself or not.
    provider.images[f"{key}-1"] = ProviderImage(content_type="image/png", data=b"s")
    provider.large_images[f"{key}-1"] = ProviderImage(
        content_type="image/png", data=b"large"
    )
    return provider


class _World:
    """Alice's film item, whose type uses `wiki` and then `films`."""

    def __init__(self, *, saveable: tuple[str, ...] = ()) -> None:
        self.history = InMemoryLinkHistory()
        self.uow = create_in_memory_enrichment_uow(
            EnrichmentRepos(
                links=InMemoryEnrichmentLinkRepository(),
                type_sources=InMemoryTypeSourceRepository(),
                runs=InMemoryEnrichmentRunRepository(),
                rejections=InMemoryRejectedMatchRepository(),
                findings=InMemoryCollectionFindingRepository(),
                history=self.history,
            )
        )
        self.item_types = InMemoryItemTypes()
        self.item_types.add_type(ALICE.id, FILM)
        self.item_types.add_item(ALICE.id, ITEM, ItemType(type=FILM))
        self.items = InMemoryItemFields()
        self.items.add(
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
        self.registry = ProviderRegistry(
            [
                _provider("wiki", WIKI, saveable="wiki" in saveable),
                _provider("films", FILMS, saveable="films" in saveable),
            ]
        )
        self.settings = InMemoryProviderSettings(["wiki", "films"])
        self.pictures = InMemoryItemPictures()
        self.save_picture = SaveSourcePicture(
            InMemoryAccessGuard(),
            self.registry,
            self.settings,
            self.pictures,
            self.item_types,
        )

    async def set_up(self) -> None:
        async with self.uow as repos:
            await repos.type_sources.replace_for_type(
                FILM.id,
                [
                    TypeSource.create(ALICE.id, FILM.id, key, "movie", {}, position)
                    for position, key in enumerate(("wiki", "films"))
                ],
                owner_id=ALICE.id,
            )
            await self.uow.commit()

    async def apply(
        self,
        *fields: tuple[str, str | None],
        actor: Actor = ALICE,
        version: datetime | None = None,
        records: dict[str, str] | None = None,
        mappings: dict[str, dict[str, str]] | None = None,
        new_fields: list[NewField] | None = None,
        pictures: list[AcceptedPicture] | None = None,
        run_id: uuid.UUID | None = None,
        providers: tuple[str, ...] | None = None,
        kept: bool = False,
    ) -> ApplyAllSourcesResult:
        return await ApplyAllSources(
            self.uow,
            InMemoryAccessGuard(),
            self.registry,
            self.settings,
            self.item_types,
            self.items,
            self.pictures,
            self.save_picture,
        ).handle(
            ApplyAllSourcesCommand(
                item_id=ITEM,
                version=version or (await self.item()).version,
                records={"wiki": "wiki-1", "films": "films-1"}
                if records is None
                else records,
                mappings=mappings or {},
                new_fields=new_fields or [],
                pictures=pictures or [],
                run_id=run_id,
                providers=providers,
                kept=kept,
                fields=[AcceptedValue(target=t, provider=p) for t, p in fields],
            ),
            actor,
        )

    async def item(self) -> ItemSnapshot:
        found = await self.items.get(ITEM, scope=InMemoryAccessGuard().scope_for(ALICE))
        assert found is not None
        return found

    async def link(self, provider: str) -> EnrichmentLink | None:
        async with self.uow as repos:
            return await repos.links.get_for_item(
                ITEM, provider, scope=InMemoryAccessGuard().scope_for(ALICE)
            )


def test_applying_from_every_source_writes_content() -> None:
    """It changes the item."""
    assert ApplyAllSources.access == Content(EnrichmentPermission.SOURCE_WRITE)


async def test_each_field_takes_the_value_of_the_source_picked() -> None:
    """One write, whichever sources the values came from."""
    world = _World()
    await world.set_up()

    result = await world.apply(("year", "films"), ("length", "films"), ("aka", None))

    item = await world.item()
    assert item.attributes == {
        "year": "1999-03-31",
        "length": 150,
        "aka": ["Matrix", "The One", "MTRX"],
    }
    assert result.applied == ["year", "length", "aka"]
    assert result.version == item.version


async def test_each_source_is_matched_and_keeps_what_it_gave() -> None:
    """Digests for the values taken from it, and every list entry it gave."""
    world = _World()
    await world.set_up()

    await world.apply(("year", "films"), ("length", "wiki"), ("aka", None))

    wiki, films = await world.link("wiki"), await world.link("films")
    assert wiki is not None
    assert films is not None
    assert wiki.fields == {
        "length": value_hash(136),
        "aka": value_hash(["Matrix", "The One"]),
    }
    assert films.fields == {
        "year": value_hash("1999-03-31"),
        "aka": value_hash(["Matrix", "MTRX"]),
    }
    assert wiki.given == {"aka": sorted([entry_key("matrix"), entry_key("the one")])}
    assert films.given == {"aka": sorted([entry_key("matrix"), entry_key("mtrx")])}


async def test_each_source_read_keeps_the_record_it_gave_on_its_match() -> None:
    """Whether or not anything was taken from it, as the source gave it."""
    world = _World()
    await world.set_up()

    await world.apply(("year", "films"))

    wiki, films = await world.link("wiki"), await world.link("films")
    assert wiki is not None
    assert films is not None
    assert wiki.kept is not None
    assert films.kept is not None
    assert (wiki.kept.external_id, films.kept.external_id) == ("wiki-1", "films-1")
    assert films.kept.read_at is not None
    assert "year" in films.kept.fields


async def test_a_match_whose_source_was_not_read_keeps_nothing_new() -> None:
    """Applying from one source leaves another source's match as it was."""
    world = _World()
    await world.set_up()
    await world.apply(("year", "films"), ("length", "wiki"))
    wiki = await world.link("wiki")
    assert wiki is not None
    wiki.drop_kept()
    async with world.uow as repos:
        await repos.links.save(wiki)

    await world.apply(
        ("year", "films"), records={"films": "films-1"}, providers=("films",)
    )

    again = await world.link("wiki")
    assert again is not None
    assert again.kept is None


async def test_a_value_two_sources_agree_on_is_remembered_for_both() -> None:
    """Both gave it, so either changing it later is noticed."""
    world = _World()
    await world.set_up()
    world.registry = ProviderRegistry(
        [_provider("wiki", {"length": 136}), _provider("films", {"length": 136.0})]
    )

    await world.apply(("length", "wiki"))

    wiki, films = await world.link("wiki"), await world.link("films")
    assert wiki is not None
    assert films is not None
    assert wiki.fields == films.fields == {"length": value_hash(136)}


async def test_an_entry_removed_after_it_was_given_is_not_proposed_again() -> None:
    """The match remembers it."""
    world = _World()
    await world.set_up()
    await world.apply(("aka", None))
    item = await world.item()
    await world.items.write(
        ITEM,
        ItemChanges(
            name=None, description=None, tags=None, attributes={"aka": ["Matrix"]}
        ),
        expected_version=item.version,
        actor=ALICE,
    )

    async with world.uow as repos:
        review = await ReviewAllSources(
            repos,
            InMemoryAccessGuard(),
            world.registry,
            world.settings,
            world.item_types,
            world.items,
            world.pictures,
        ).handle(ReviewAllSourcesQuery(item_id=ITEM), ALICE)

    row = next(r for r in review.rows if r.target == "aka")
    assert row.proposed == ["Matrix"]


async def test_a_record_chosen_is_matched_even_if_nothing_is_taken_from_it() -> None:
    """Picking it said it is this item."""
    world = _World()
    await world.set_up()

    await world.apply(("length", "wiki"))

    films = await world.link("films")
    assert films is not None
    assert (films.external_id, films.fields) == ("films-1", {})


async def test_a_match_that_gives_nothing_this_time_is_left_as_it_was() -> None:
    """Only the sources taken from are written to."""
    world = _World()
    await world.set_up()
    await world.apply(("year", "films"))
    before = await world.link("films")
    assert before is not None

    await world.apply(("length", "wiki"), records={})

    after = await world.link("films")
    assert after is not None
    assert (after.fetched_at, after.fields) == (before.fetched_at, before.fields)


async def test_where_the_fields_went_is_remembered_for_the_type() -> None:
    """The next item of the type needs no choosing."""
    world = _World()
    await world.set_up()

    await world.apply(("length", "wiki"), mappings={"films": {"aka": "tags"}})

    async with world.uow as repos:
        wiki, films = await repos.type_sources.list_for_type(
            FILM.id, scope=InMemoryAccessGuard().scope_for(ALICE)
        )
    assert wiki.mapping == {"length": "length"}
    assert films.mapping == {"aka": "tags"}


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ((), "at least one"),
        ((("year", "wiki"), ("year", "films")), "once"),
        ((("name", "wiki"),), "no source offers"),
        ((("year", "gone"),), "does not offer"),
        ((("year", None),), "does not offer"),
    ],
)
async def test_a_choice_that_cannot_be_honoured_is_refused(
    fields: tuple[tuple[str, str | None], ...], message: str
) -> None:
    """Nothing is written."""
    world = _World()
    await world.set_up()

    with pytest.raises(ValidationError, match=message):
        await world.apply(*fields)
    assert (await world.item()).attributes == {}


async def test_an_item_changed_since_the_review_is_left_alone() -> None:
    """The review is shown again instead."""
    world = _World()
    await world.set_up()

    with pytest.raises(StaleVersionError):
        await world.apply(("year", "wiki"), version=datetime(2026, 1, 1, tzinfo=UTC))


async def test_another_persons_item_is_not_found() -> None:
    """Someone else's item reveals nothing."""
    world = _World()
    await world.set_up()

    with pytest.raises(ItemNotFoundError):
        await world.apply(("year", "wiki"), actor=BOB, version=VERSION)


async def _own_field_world() -> _World:
    """The item also has a field of its own, `nick`."""
    world = _World()
    await world.set_up()
    item = await world.item()
    fields = {**FIELDS, "nick": FieldInfo(kind=TargetKind.TEXT, label="Nick", own=True)}
    world.items.add(ALICE.id, ITEM, replace(item, fields=fields))
    return world


async def _types_mappings(world: _World) -> list[dict[str, str]]:
    async with world.uow as repos:
        sources = await repos.type_sources.list_for_type(
            FILM.id, scope=InMemoryAccessGuard().scope_for(ALICE)
        )
    return [source.mapping for source in sources]


async def test_a_choice_of_the_items_own_field_stays_with_the_item() -> None:
    """The type, whose other items lack the field, learns nothing of it."""
    world = await _own_field_world()

    await world.apply(("nick", "wiki"), mappings={"wiki": {"year": "nick"}})

    wiki = await world.link("wiki")
    assert wiki is not None
    assert wiki.own_mapping == {"year": "nick"}
    assert await _types_mappings(world) == [{}, {}]


async def test_the_next_review_puts_it_in_the_same_place() -> None:
    """No choosing again."""
    world = await _own_field_world()
    await world.apply(("nick", "wiki"), mappings={"wiki": {"year": "nick"}})

    async with world.uow as repos:
        review = await ReviewAllSources(
            repos,
            InMemoryAccessGuard(),
            world.registry,
            world.settings,
            world.item_types,
            world.items,
            world.pictures,
        ).handle(ReviewAllSourcesQuery(item_id=ITEM), ALICE)

    row = next(r for r in review.rows if r.target == "nick")
    assert [offer.provider for offer in row.offers] == ["wiki"]


async def test_sending_it_to_a_field_of_the_type_forgets_the_items_own_choice() -> None:
    """The newer choice wins."""
    world = await _own_field_world()
    await world.apply(("nick", "wiki"), mappings={"wiki": {"year": "nick"}})

    await world.apply(("name", "wiki"), mappings={"wiki": {"year": "name"}})

    wiki = await world.link("wiki")
    assert wiki is not None
    assert wiki.own_mapping == {}
    assert (await _types_mappings(world))[0] == {"year": "name"}


PEOPLE = NewField(key="people", label="People", kind=TargetKind.ORDERED_LIST)


async def _review(world: _World, **query: object) -> AllSourcesReview:
    async with world.uow as repos:
        return await ReviewAllSources(
            repos,
            InMemoryAccessGuard(),
            world.registry,
            world.settings,
            world.item_types,
            world.items,
            world.pictures,
        ).handle(
            ReviewAllSourcesQuery(
                item_id=ITEM,
                **{"records": {"wiki": "wiki-1", "films": "films-1"}, **query},  # type: ignore[arg-type]
            ),
            ALICE,
        )


async def _crew_world() -> _World:
    world = _World()
    await world.set_up()
    world.registry = ProviderRegistry(
        [
            _provider("wiki", {"crew": ["Lana"], "motto": "Free your mind"}),
            _provider("films", {"people": ["Lilly"]}),
        ]
    )
    return world


async def test_a_new_field_is_reviewed_with_what_would_fill_it() -> None:
    """A source's field of the same name joins it unasked."""
    world = await _crew_world()

    review = await _review(
        world, new_fields=[PEOPLE], mappings={"wiki": {"crew": "people"}}
    )

    row = next(r for r in review.rows if r.target == "people")
    assert [o.value for o in row.offers] == [["Lana"], ["Lilly"]]
    assert row.proposed == ["Lana"]
    assert review.fields["people"] == "People"
    assert review.own_fields == ["people"]
    assert "people" in review.taken_keys


async def test_applying_adds_the_field_and_keeps_where_it_came_from() -> None:
    """On the item and its matches, not the type."""
    world = await _crew_world()

    await world.apply(
        ("people", None), new_fields=[PEOPLE], mappings={"wiki": {"crew": "people"}}
    )

    item = await world.item()
    assert item.attributes == {"people": ["Lana"]}
    assert item.fields["people"].own
    wiki = await world.link("wiki")
    assert wiki is not None
    assert wiki.own_mapping == {"crew": "people"}
    assert all("people" not in m.values() for m in await _types_mappings(world))


async def test_a_new_field_left_unticked_is_neither_added_nor_remembered() -> None:
    """It was only proposed."""
    world = await _crew_world()
    motto = NewField(key="saying", label="Saying", kind=TargetKind.TEXT)

    await world.apply(
        ("people", None),
        new_fields=[PEOPLE, motto],
        mappings={"wiki": {"crew": "people", "motto": "saying"}},
    )

    item = await world.item()
    assert "saying" not in item.fields
    wiki = await world.link("wiki")
    assert wiki is not None
    assert wiki.own_mapping == {"crew": "people"}


WIKI_PICTURE = AcceptedPicture(provider="wiki", ref="wiki-1")


async def test_the_review_offers_the_pictures_of_sources_that_allow_keeping_them() -> (
    None
):
    """One for each source read whose terms allow it, saved or not."""
    world = _World(saveable=("wiki",))
    await world.set_up()

    review = await _review(world)

    assert [(p.provider, p.label, p.ref, p.saved) for p in review.pictures] == [
        ("wiki", "Wiki", "wiki-1", False)
    ]


async def test_the_review_marks_a_picture_the_item_already_holds() -> None:
    """A copy already kept is shown as saved, so it is not kept again."""
    world = _World(saveable=("wiki",))
    await world.set_up()
    await world.apply(("year", "wiki"), pictures=[WIKI_PICTURE])

    review = await _review(world)

    assert [p.saved for p in review.pictures] == [True]


async def test_a_source_that_does_not_allow_it_offers_no_picture() -> None:
    """The default: nothing is offered to keep."""
    world = _World()
    await world.set_up()

    assert (await _review(world)).pictures == []


async def test_ticked_pictures_are_kept_with_the_fields() -> None:
    """The fields are written, and each picture kept as the item's own file."""
    world = _World(saveable=("wiki",))
    await world.set_up()

    result = await world.apply(
        ("year", "wiki"),
        pictures=[AcceptedPicture(provider="wiki", ref="wiki-1", as_cover=True)],
    )

    [kept] = world.pictures.saved
    assert (kept.picture.provider, kept.picture.ref) == ("wiki", "wiki-1")
    assert kept.picture.data == b"large"
    assert kept.as_cover is True
    assert (result.pictures, result.problems) == (1, [])
    assert (await world.item()).attributes == {"year": "1999"}


async def test_an_apply_by_hand_is_one_group_in_the_history() -> None:
    """The item's values, its links and its pictures share a group to undo together."""
    world = _World(saveable=("wiki",))
    await world.set_up()

    await world.apply(
        ("year", "wiki"),
        pictures=[AcceptedPicture(provider="wiki", ref="wiki-1")],
    )

    [group] = set(world.items.groups)
    assert group is not None
    assert {change.origin.group_id for change in _recorded(world)} == {group}
    assert [kept.group_id for kept in world.pictures.saved] == [group]


async def test_an_apply_in_a_run_is_grouped_by_the_run_alone() -> None:
    """A run's items already share the run, so there is no group of their own."""
    world = _World(saveable=("wiki",))
    await world.set_up()
    run_id = uuid.uuid7()

    await world.apply(
        ("year", "wiki"),
        pictures=[AcceptedPicture(provider="wiki", ref="wiki-1")],
        run_id=run_id,
    )

    assert world.items.groups == [None]
    assert {change.origin.group_id for change in _recorded(world)} == {None}
    assert [kept.group_id for kept in world.pictures.saved] == [None]


async def test_pictures_can_be_applied_alone() -> None:
    """With no field ticked, only the picture is kept and the item's values stay."""
    world = _World(saveable=("wiki",))
    await world.set_up()
    before = await world.item()

    result = await world.apply(pictures=[WIKI_PICTURE])

    assert result.applied == []
    assert result.pictures == 1
    assert result.version == before.version
    assert (await world.item()).attributes == {}


async def test_nothing_ticked_is_refused() -> None:
    """A field or a picture has to be ticked."""
    world = _World(saveable=("wiki",))
    await world.set_up()

    with pytest.raises(ValidationError, match="at least one"):
        await world.apply()


async def test_a_picture_already_held_is_not_kept_twice() -> None:
    """Keeping the same picture again leaves the one file."""
    world = _World(saveable=("wiki",))
    await world.set_up()
    await world.apply(pictures=[WIKI_PICTURE])

    again = await world.apply(pictures=[WIKI_PICTURE])

    assert again.pictures == 0
    assert len(world.pictures.saved) == 1


async def test_a_picture_that_cannot_be_kept_is_told_without_stopping_the_rest() -> (
    None
):
    """The fields are written; the picture's problem is said in words.

    A picture from a source that does not save them itself is still kept when chosen.
    """
    world = _World(saveable=("wiki",))
    await world.set_up()

    result = await world.apply(
        ("year", "wiki"),
        pictures=[
            AcceptedPicture(provider="wiki", ref="gone"),
            AcceptedPicture(provider="films", ref="films-1"),
        ],
    )

    assert result.pictures == 1
    assert len(result.problems) == 1
    assert result.problems[0].startswith("wiki: ")
    assert (await world.item()).attributes == {"year": "1999"}


async def test_the_review_says_whether_the_item_has_a_cover() -> None:
    """So a picture kept as the cover is known to replace one."""
    world = _World(saveable=("wiki",))
    await world.set_up()

    assert (await _review(world)).has_cover is False
    world.pictures.cover = True
    assert (await _review(world)).has_cover is True


async def _take_back(
    world: _World, target: str, provider: str = "wiki", actor: Actor = ALICE
) -> TakeBackResult:
    return await TakeBackField(world.uow, InMemoryAccessGuard(), world.items).handle(
        TakeBackFieldCommand(item_id=ITEM, provider=provider, target=target), actor
    )


def _recorded(world: _World) -> list[LinkChange]:
    return [change for change, _ in world.history.recorded]


async def test_what_a_run_applied_is_recorded_with_the_run() -> None:
    """The run's id is on each link entry, so the run's changes group together."""
    world = _World()
    await world.set_up()
    run_id = uuid.uuid7()

    await world.apply(("year", "wiki"), run_id=run_id)

    changes = _recorded(world)
    assert {change.action for change in changes} == {LinkAction.ADDED}
    assert {change.origin for change in changes} == {Origin(run_id=run_id)}


async def test_taking_back_a_field_records_the_link_forgetting_it() -> None:
    """The digest the source gave leaves the link, in the history as an edit."""
    world = _World()
    await world.set_up()
    await world.apply(("year", "wiki"), ("length", "wiki"))
    before = len(_recorded(world))

    result = await _take_back(world, "length")

    change = _recorded(world)[before]
    assert (change.action, change.provider) == (LinkAction.UPDATED, "wiki")
    assert change.origin == Origin(cause="edit", group_id=result.group_id)
    assert world.items.groups[-1] == result.group_id
    assert "fields.length" in change.changes
    assert "new" not in change.changes["fields.length"]


async def test_taking_back_one_field_clears_it_and_forgets_the_source_gave_it() -> None:
    """The other fields and the link stay; the next review sees the field as new."""
    world = _World()
    await world.set_up()
    await world.apply(("year", "wiki"), ("length", "wiki"))

    result = await _take_back(world, "length")

    assert (await world.item()).attributes == {"year": "1999"}
    link = await world.link("wiki")
    assert link is not None
    assert set(link.fields) == {"year"}
    assert link.external_id == "wiki-1"
    assert result.group_id in world.items.groups


async def test_a_list_loses_only_the_entries_the_source_gave() -> None:
    """What the person added, and what another source gave, is kept."""
    world = _World()
    await world.set_up()
    await world.apply(("aka", None))
    item = await world.item()
    world.items.add(
        ALICE.id,
        ITEM,
        replace(item, attributes={"aka": [*item.attributes["aka"], "Mine"]}),
    )

    await _take_back(world, "aka")

    assert (await world.item()).attributes == {"aka": ["MTRX", "Mine"]}


async def test_a_value_the_person_changed_since_is_not_taken_back() -> None:
    """It is theirs now, and nothing is touched."""
    world = _World()
    await world.set_up()
    await world.apply(("length", "wiki"))
    item = await world.item()
    world.items.add(ALICE.id, ITEM, replace(item, attributes={"length": 999}))

    with pytest.raises(NothingToTakeBackError):
        await _take_back(world, "length")

    assert (await world.item()).attributes == {"length": 999}


async def test_taking_back_needs_a_match_and_an_item_the_person_can_see() -> None:
    """A source the item is not matched to, or an item that is not theirs."""
    world = _World()
    await world.set_up()
    await world.apply(("length", "wiki"))

    with pytest.raises(LinkNotFoundError):
        await _take_back(world, "length", provider="elsewhere")
    with pytest.raises(ItemNotFoundError):
        await _take_back(world, "length", actor=BOB)


def test_taking_back_is_content_write_access() -> None:
    """It changes the item."""
    assert TakeBackField.access == Content(EnrichmentPermission.SOURCE_WRITE)


async def _linked_and_kept() -> _World:
    """Both sources matched, with what each gave kept on its match."""
    world = _World()
    await world.set_up()
    await world.apply(("year", "films"), ("length", "wiki"))
    return world


def _calls(world: _World) -> int:
    return sum(
        provider.calls
        for provider in world.registry.all()
        if isinstance(provider, InMemoryEnrichmentProvider)
    )


async def test_a_review_of_what_was_kept_asks_no_source() -> None:
    """Each source says when it gave what is shown."""
    world = await _linked_and_kept()
    before = _calls(world)

    review = await _review(world, records={}, kept=True)

    assert _calls(world) == before
    assert {s.provider: s.status for s in review.sources} == {
        "wiki": SourceStatus.READ,
        "films": SourceStatus.READ,
    }
    assert all(s.read_at is not None for s in review.sources)


async def test_a_match_with_nothing_kept_is_not_yet_read() -> None:
    """Rather than asking its source as the panel opens."""
    world = await _linked_and_kept()
    wiki = await world.link("wiki")
    assert wiki is not None
    wiki.drop_kept()
    async with world.uow as repos:
        await repos.links.save(wiki)

    review = await _review(world, records={}, kept=True)

    states = {s.provider: s for s in review.sources}
    assert states["wiki"].status == SourceStatus.NOT_YET_READ
    assert states["wiki"].read_at is None
    assert states["films"].status == SourceStatus.READ


async def test_what_was_kept_of_another_record_is_never_shown() -> None:
    """A copy kept before the match moved speaks for nothing the match points at now."""
    world = await _linked_and_kept()
    wiki = await world.link("wiki")
    assert wiki is not None
    assert wiki.kept is not None
    wiki.kept = replace(wiki.kept, external_id="Q-other")
    async with world.uow as repos:
        await repos.links.save(wiki)

    review = await _review(world, records={}, kept=True)

    states = {s.provider: s.status for s in review.sources}
    assert states == {"wiki": SourceStatus.NOT_YET_READ, "films": SourceStatus.READ}


async def test_what_was_kept_past_its_source_s_terms_is_not_shown() -> None:
    """Even before the nightly job forgets it."""
    world = await _linked_and_kept()
    world.registry = ProviderRegistry(
        [
            _provider("wiki", WIKI),
            _provider("films", FILMS, keep_for=timedelta(days=1)),
        ]
    )

    with time_machine.travel(datetime.now(UTC) + timedelta(days=2)):
        review = await _review(world, records={}, kept=True)

    states = {s.provider: s.status for s in review.sources}
    assert states == {"wiki": SourceStatus.READ, "films": SourceStatus.NOT_YET_READ}


async def test_what_was_kept_cannot_be_mixed_with_a_record_chosen() -> None:
    """Only a match's own record is kept."""
    world = await _linked_and_kept()

    with pytest.raises(ValidationError):
        await _review(world, kept=True)


async def test_applying_what_was_kept_writes_it_without_asking_the_source() -> None:
    """Add in the panel writes what the panel showed."""
    world = await _linked_and_kept()
    before = _calls(world)
    item = await world.item()

    result = await world.apply(("aka", None), records={}, kept=True)

    assert _calls(world) == before
    assert result.applied == ["aka"]
    assert (await world.item()).version != item.version
