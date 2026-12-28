"""Enriching an item in one go from the sources that are certain."""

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
from app.modules.enrichment.application.enrich_now import (
    EnrichNow,
    EnrichNowCommand,
    EnrichNowResult,
    EnrichOutcome,
)
from app.modules.enrichment.application.match_by_name import link_by_name
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.application.save_source_picture import SaveSourcePicture
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.modules.enrichment.domain.link_history import LinkAction
from app.modules.enrichment.domain.provider import (
    Candidate,
    EnrichedRecord,
    ProviderImage,
    ProviderInfo,
    RecordKind,
    SourceRecord,
)
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot
from app.modules.enrichment.domain.type_source import TypeSource
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.field_hash import value_hash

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
    "aka": FieldInfo(kind=TargetKind.ORDERED_LIST, label="Also known as"),
}
WIKI = {"year": "1999", "length": 136, "aka": ["Matrix", "The One"]}
FILMS = {"year": "1999-03-31", "length": 150, "aka": ["matrix", "MTRX"]}

if TYPE_CHECKING:
    from collections.abc import Sequence

MAPPING = {"year": "year", "length": "length", "aka": "aka"}


def _provider(
    key: str, record: dict[str, object], *, saveable: bool = False
) -> InMemoryEnrichmentProvider:
    info = ProviderInfo(
        key=key,
        label=key.title(),
        kinds=(RecordKind(key="movie", label="Movies"),),
        pictures_saveable=saveable,
    )
    provider = InMemoryEnrichmentProvider(info, {"movie": {f"{key}-1": ("M", record)}})
    if saveable:
        provider.images[f"{key}-1"] = ProviderImage(content_type="image/png", data=b"s")
        provider.large_images[f"{key}-1"] = ProviderImage(
            content_type="image/png", data=b"large"
        )
    return provider


class _World:
    """Alice's film item, whose type uses `wiki`, with `films` too if she links it."""

    def __init__(
        self,
        *,
        attributes: dict[str, object] | None = None,
        saveable: tuple[str, ...] = (),
        enrich_pictures: bool = False,
    ) -> None:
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
        film = replace(FILM, enrich_pictures=enrich_pictures)
        self.item_types.add_type(ALICE.id, film)
        self.item_types.add_item(ALICE.id, ITEM, ItemType(type=film))
        self.items = InMemoryItemFields()
        self.items.add(
            ALICE.id,
            ITEM,
            ItemSnapshot(
                name="The Matrix",
                description=None,
                tags=[],
                attributes=attributes or {},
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

    async def set_up(
        self,
        *,
        linked: tuple[str, ...] = ("wiki",),
        mapped: tuple[str, ...] = ("wiki", "films"),
    ) -> None:
        async with self.uow as repos:
            await repos.type_sources.replace_for_type(
                FILM.id,
                [
                    TypeSource.create(
                        ALICE.id,
                        FILM.id,
                        key,
                        "movie",
                        MAPPING if key in mapped else {},
                        position,
                    )
                    for position, key in enumerate(("wiki", "films"))
                ],
                owner_id=ALICE.id,
            )
            for key in linked:
                await repos.links.add(
                    EnrichmentLink.create(ALICE.id, ITEM, key, "movie", f"{key}-1", {})
                )
            await self.uow.commit()

    async def enrich(
        self,
        *,
        actor: Actor = ALICE,
        link: bool = True,
        run_id: uuid.UUID | None = None,
        cover: bool = True,
    ) -> EnrichNowResult:
        return await EnrichNow(
            self.uow,
            InMemoryAccessGuard(),
            self.registry,
            self.settings,
            self.item_types,
            self.items,
            self.pictures,
            self.save_picture,
        ).handle(
            EnrichNowCommand(item_id=ITEM, link=link, run_id=run_id, cover=cover),
            actor,
        )

    async def item(self) -> ItemSnapshot:
        found = await self.items.get(ITEM, scope=InMemoryAccessGuard().scope_for(ALICE))
        assert found is not None
        return found


def test_enriching_in_one_go_writes_content() -> None:
    """It changes the item."""
    assert EnrichNow.access == Content(EnrichmentPermission.SOURCE_WRITE)


async def test_a_matched_source_fills_every_empty_field() -> None:
    """The type's saved mapping places each value, and the result says who gave it."""
    world = _World()
    await world.set_up()

    result = await world.enrich()

    assert result.outcome is EnrichOutcome.FILLED
    assert sorted(result.applied) == ["aka", "length", "year"]
    assert result.filled_by == {"wiki": 3}
    assert (await world.item()).attributes == {
        "year": "1999",
        "length": 136,
        "aka": ["Matrix", "The One"],
    }
    assert result.group_id in world.items.groups


async def test_a_type_that_asks_keeps_a_source_picture_as_the_cover() -> None:
    """The first picture a source allows to be kept, for an item with no cover."""
    world = _World(saveable=("wiki",), enrich_pictures=True)
    await world.set_up()

    result = await world.enrich()

    assert result.pictures == 1
    [kept] = world.pictures.saved
    assert (kept.picture.provider, kept.picture.ref, kept.as_cover) == (
        "wiki",
        "wiki-1",
        True,
    )
    assert result.group_id in world.items.groups


async def test_a_type_that_does_not_ask_keeps_no_picture() -> None:
    """The default: only values are filled in."""
    world = _World(saveable=("wiki",))
    await world.set_up()

    result = await world.enrich()

    assert result.pictures == 0
    assert world.pictures.saved == []


async def test_an_item_with_a_cover_keeps_it() -> None:
    """No picture is kept for an item that already has a cover."""
    world = _World(saveable=("wiki",), enrich_pictures=True)
    world.pictures.cover = True
    await world.set_up()

    result = await world.enrich()

    assert result.pictures == 0
    assert result.outcome is EnrichOutcome.FILLED


async def test_a_source_that_does_not_allow_it_gives_no_picture() -> None:
    """Nothing is offered where the terms do not allow keeping."""
    world = _World(enrich_pictures=True)
    await world.set_up()

    assert (await world.enrich()).pictures == 0


async def test_a_picture_alone_is_kept_when_there_is_nothing_to_fill() -> None:
    """The item has every value already; the cover is still kept."""
    world = _World(
        attributes={"year": "1999", "length": 136, "aka": ["Matrix", "The One"]},
        saveable=("wiki",),
        enrich_pictures=True,
    )
    await world.set_up()

    result = await world.enrich()

    assert result.outcome is EnrichOutcome.FILLED
    assert (result.applied, result.pictures) == ([], 1)


async def test_the_picture_is_not_kept_again_by_a_second_go() -> None:
    """The first go gave the item its cover, so the second keeps no more."""
    world = _World(saveable=("wiki",), enrich_pictures=True)
    await world.set_up()
    await world.enrich()
    world.pictures.cover = True

    again = await world.enrich()

    assert again.pictures == 0
    assert len(world.pictures.saved) == 1


async def test_a_value_the_person_typed_is_left_alone_and_listed() -> None:
    """A differing value is never replaced; it is listed to be reviewed."""
    world = _World(attributes={"length": 90})
    await world.set_up()

    result = await world.enrich()

    assert (await world.item()).attributes["length"] == 90
    assert result.skipped == ["length"]
    assert "length" not in result.applied
    assert sorted(result.applied) == ["aka", "year"]


async def test_a_list_the_person_started_is_not_added_to() -> None:
    """Only an empty field is filled, so a list with entries is left to a review."""
    world = _World(attributes={"aka": ["Neo"]})
    await world.set_up()

    result = await world.enrich()

    assert (await world.item()).attributes["aka"] == ["Neo"]
    assert "aka" in result.skipped


async def test_a_list_a_source_only_has_more_entries_for_is_not_a_difference() -> None:
    """Listed again on every run otherwise, though nothing disagrees."""
    world = _World(attributes={"aka": ["Matrix"]})
    await world.set_up()

    result = await world.enrich()

    assert (await world.item()).attributes["aka"] == ["Matrix"]
    assert "aka" not in result.skipped


async def test_a_value_the_item_already_has_is_not_a_difference() -> None:
    """The same value needs neither writing nor reviewing."""
    world = _World(
        attributes={"year": "1999", "length": 136, "aka": ["Matrix", "The One"]}
    )
    await world.set_up()

    result = await world.enrich()

    assert result.outcome is EnrichOutcome.NOTHING_TO_FILL
    assert result.skipped == []
    assert result.group_id is None


async def test_a_source_with_no_match_is_left_to_a_review() -> None:
    """Nothing is linked, so nothing is filled and the source says so."""
    world = _World()
    await world.set_up(linked=())

    result = await world.enrich()

    assert result.outcome is EnrichOutcome.NEEDS_REVIEW
    assert result.applied == []
    assert result.review == {
        "wiki": "No match at Wiki yet.",
        "films": "No match at Films yet.",
    }
    assert (await world.item()).attributes == {}


async def test_a_source_with_no_saved_mapping_starts_from_the_proposed_one() -> None:
    """Fields are placed by name and kind, and the type keeps where they went."""
    world = _World()
    await world.set_up(linked=("wiki",), mapped=())

    result = await world.enrich()

    assert result.outcome is EnrichOutcome.FILLED
    assert result.filled_by == {"wiki": 3}
    async with world.uow as repos:
        saved = await repos.type_sources.list_for_type(
            FILM.id, scope=InMemoryAccessGuard().scope_for(ALICE)
        )
    assert {s.provider: s.mapping for s in saved}["wiki"] == {
        "year": "year",
        "length": "length",
        "aka": "aka",
    }


async def test_a_source_with_nothing_that_fits_is_left_to_a_review() -> None:
    """Without a saved mapping or a proposal, nothing is placed and it says so."""
    world = _World()
    world.registry = ProviderRegistry(
        [_provider("wiki", {"zzz": 1}), _provider("films", FILMS)]
    )
    await world.set_up(linked=("wiki", "films"), mapped=("films",))

    result = await world.enrich()

    assert result.review == {"wiki": "Nothing from Wiki fits this type's fields."}
    assert result.filled_by == {"films": 3}


async def test_a_field_takes_the_value_of_the_source_ranked_for_it() -> None:
    """The type order is the default; a rank puts the other source first for a field."""
    world = _World()
    await world.set_up(linked=("wiki", "films"))
    async with world.uow as repos:
        await repos.type_sources.replace_for_type(
            FILM.id,
            [
                TypeSource.create(ALICE.id, FILM.id, "wiki", "movie", MAPPING, 0),
                TypeSource.create(
                    ALICE.id,
                    FILM.id,
                    "films",
                    "movie",
                    MAPPING,
                    1,
                    field_rank={"length": 0},
                ),
            ],
            owner_id=ALICE.id,
        )
        await world.uow.commit()

    await world.enrich()

    attributes = (await world.item()).attributes
    assert attributes["length"] == 150
    # Not ranked, so the first source's year, completed by the fuller date that agrees.
    assert attributes["year"] == "1999-03-31"


async def test_an_item_that_cannot_be_seen_is_not_found() -> None:
    """Another person's item is as good as missing."""
    world = _World()
    await world.set_up()

    with pytest.raises(ItemNotFoundError):
        await world.enrich(actor=BOB)


async def test_a_source_that_cannot_be_read_says_why() -> None:
    """A match whose record is gone is left to a review, and the rest still fills."""
    world = _World()
    await world.set_up(linked=("films",))
    async with world.uow as repos:
        await repos.links.add(
            EnrichmentLink.create(ALICE.id, ITEM, "wiki", "movie", "wiki-gone", {})
        )
        await world.uow.commit()

    result = await world.enrich()

    assert "wiki-gone" in result.review["wiki"]
    assert result.filled_by == {"films": 3}


async def test_an_item_without_fields_is_not_found() -> None:
    """A type's item that has no readable fields is as good as missing."""
    world = _World()
    await world.set_up()
    world.items = InMemoryItemFields()

    with pytest.raises(ItemNotFoundError):
        await world.enrich()


class _NameOnly(InMemoryEnrichmentProvider):
    """A source that can be searched by name but cannot look a record up by id."""

    async def find(self, kind: str, identifiers: Sequence[str]) -> list[Candidate]:
        return []


def _named(key: str, title: str) -> InMemoryEnrichmentProvider:
    info = ProviderInfo(
        key=key, label=key.title(), kinds=(RecordKind(key="movie", label="Movies"),)
    )
    provider = _NameOnly(info, {"movie": {f"{key}-1": (title, FILMS)}})
    provider.identifiers[f"{key}-1"] = ("imdb:tt0133093",)
    return provider


async def _shared_world(films: InMemoryEnrichmentProvider | None = None) -> _World:
    """Matched at `wiki`, whose record shares an id with the one at `films`."""
    world = _World()
    world.registry = ProviderRegistry(
        [_named("wiki", "The Matrix"), films or _named("films", "The Matrix")]
    )
    await world.set_up()
    async with world.uow as repos:
        link = await repos.links.get_for_item(
            ITEM, "wiki", scope=InMemoryAccessGuard().scope_for(ALICE)
        )
        assert link is not None
        link.know(("imdb:tt0133093",))
        await world.uow.commit()
    return world


async def test_a_source_is_matched_by_name_where_an_id_vouches_for_it() -> None:
    """The name finds a record, and the id another match shares confirms it."""
    world = await _shared_world()

    result = await world.enrich()

    assert result.filled_by.keys() == {"wiki", "films"}
    assert result.linked == ["films"]
    assert "films" not in result.review
    first = next(c for c, _ in world.history.recorded if c.provider == "films")
    assert (first.action, first.origin.cause) == (LinkAction.ADDED, "system")


async def test_a_name_that_two_results_share_is_left_to_a_review() -> None:
    """Nothing tells the results apart, so a person has to choose."""
    world = _World()
    films = _named("films", "The Matrix")
    films._records = {
        "movie": {"films-1": ("The Matrix", FILMS), "films-2": ("The Matrix", FILMS)}
    }
    world.registry = ProviderRegistry([_named("wiki", "The Matrix"), films])
    await world.set_up(linked=())

    result = await world.enrich()

    assert result.review["films"] == "No match at Films yet."


async def test_the_only_result_with_the_name_is_not_matched_without_a_year() -> None:
    """A name alone may be a namesake, so nothing is linked without a year."""
    world = _World()
    films = _named("films", "The Matrix")
    films.identifiers["films-1"] = ("imdb:tt9999999",)
    world.registry = ProviderRegistry([_named("wiki", "The Matrix"), films])
    await world.set_up(linked=())

    result = await world.enrich()

    assert result.linked == []
    assert result.filled_by == {}


async def test_sources_that_agree_on_the_name_and_an_id_are_both_linked() -> None:
    """One result each, sharing an IMDb id: they agree who this is (#1782)."""
    world = _World()
    world.registry = ProviderRegistry(
        [_named("wiki", "The Matrix"), _named("films", "The Matrix")]
    )
    await world.set_up(linked=())

    result = await world.enrich()

    assert sorted(result.linked) == ["films", "wiki"]


class _SilentSearch(_NameOnly):
    """Its search leaves out the ids that its records state."""

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        found = await super().search(kind, text, limit=limit, offset=offset)
        return [replace(candidate, identifiers=()) for candidate in found]


async def test_a_record_stating_a_shared_id_is_matched_though_the_search_omits_it() -> (
    None
):
    """The best results are read, so an id on the record vouches for it."""
    base = _named("films", "The Matrix")
    silent = _SilentSearch(base.info, {"movie": {"films-1": ("The Matrix", FILMS)}})
    silent.identifiers = base.identifiers
    world = await _shared_world(silent)

    result = await world.enrich()

    assert "films" in result.linked


async def test_a_record_stating_another_id_is_not_matched_by_name() -> None:
    """The same name at a source, but the record is someone else."""
    base = _named("films", "The Matrix")
    other = _SilentSearch(base.info, {"movie": {"films-1": ("The Matrix", FILMS)}})
    other.identifiers["films-1"] = ("imdb:tt9999999",)
    world = await _shared_world(other)

    result = await world.enrich()

    assert "films" not in result.linked


class _Down(InMemoryEnrichmentProvider):
    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        raise ProviderUnavailableError("down")


async def test_a_source_that_cannot_be_searched_is_skipped() -> None:
    """The rest still fill."""
    info = ProviderInfo(
        key="films", label="Films", kinds=(RecordKind(key="movie", label="Movies"),)
    )
    world = await _shared_world(_Down(info, {"movie": {"films-1": ("M", FILMS)}}))

    result = await world.enrich()

    assert result.filled_by.keys() == {"wiki"}
    assert result.review["films"] == "No match at Films yet."


class _Racing(_NameOnly):
    """Finds its record, and the item is matched here before the search returns."""

    world: _World

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        found = await super().search(kind, text, limit=limit, offset=offset)
        async with self.world.uow as repos:
            await repos.links.add(
                EnrichmentLink.create(ALICE.id, ITEM, "films", "movie", "films-1", {})
            )
            await self.world.uow.commit()
        return found


async def test_a_match_made_while_searching_is_not_replaced() -> None:
    """Only one link per source is ever kept."""
    base = _named("films", "The Matrix")
    racing = _Racing(base.info, {"movie": {"films-1": ("The Matrix", FILMS)}})
    racing.identifiers = base.identifiers
    world = await _shared_world(racing)
    racing.world = world

    result = await world.enrich()

    assert "films" in result.filled_by


async def test_an_item_with_no_name_is_not_searched() -> None:
    """There is nothing to search for."""
    world = await _shared_world()
    item = await world.item()
    nameless = ItemSnapshot(
        name=" ",
        description=None,
        tags=[],
        attributes=item.attributes,
        version=item.version,
        fields=FIELDS,
    )
    scope = InMemoryAccessGuard().scope_for(ALICE)

    made = await link_by_name(
        world.uow,
        world.registry,
        world.settings,
        world.item_types,
        ITEM,
        nameless,
        ALICE,
        scope,
    )

    assert made == 0


async def test_an_item_that_cannot_be_seen_is_not_matched_by_name() -> None:
    """Another person's item is as good as missing."""
    world = await _shared_world()

    with pytest.raises(ItemNotFoundError):
        await link_by_name(
            world.uow,
            world.registry,
            world.settings,
            world.item_types,
            uuid.uuid4(),
            await world.item(),
            ALICE,
            InMemoryAccessGuard().scope_for(ALICE),
        )


async def test_an_untyped_item_is_not_matched_by_name() -> None:
    """With no type there are no sources to search."""
    world = await _shared_world()
    world.item_types.add_item(ALICE.id, ITEM, ItemType(type=None))

    made = await link_by_name(
        world.uow,
        world.registry,
        world.settings,
        world.item_types,
        ITEM,
        await world.item(),
        ALICE,
        InMemoryAccessGuard().scope_for(ALICE),
    )

    assert made == 0


async def test_without_linking_only_the_linked_sources_fill_the_item() -> None:
    """An enrich run's way: nothing is matched first, by id or by name."""
    world = await _shared_world()

    result = await world.enrich(link=False)

    assert result.linked == []
    assert result.filled_by.keys() == {"wiki"}
    assert [c.action for c, _ in world.history.recorded if c.provider == "films"] == []


async def test_a_run_groups_what_it_writes_by_the_run() -> None:
    """So the run's writes, item after item, are undone together."""
    world = _World()
    await world.set_up()
    run_id = uuid.uuid4()

    result = await world.enrich(link=False, run_id=run_id)

    assert result.outcome is EnrichOutcome.FILLED
    assert world.items.runs == [run_id]
    assert world.items.groups == [None]
    assert result.group_id is None


async def test_with_the_cover_off_no_picture_is_kept() -> None:
    """A run leaves the cover to the person, item by item."""
    world = _World(saveable=("wiki",), enrich_pictures=True)
    await world.set_up()

    result = await world.enrich(cover=False)

    assert result.pictures == 0
    assert world.pictures.saved == []


class _Busy(InMemoryEnrichmentProvider):
    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        raise ProviderBusyError("Films is busy just now.")

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        raise ProviderBusyError("Films is busy just now.")


async def test_a_linked_source_that_does_not_answer_is_named_to_try_again() -> None:
    """Apart from one that only has nothing that fits."""
    world = _World()
    info = ProviderInfo(
        key="films", label="Films", kinds=(RecordKind(key="movie", label="Movies"),)
    )
    world.registry = ProviderRegistry(
        [
            _provider("wiki", WIKI),
            _Busy(info, {"movie": {"films-1": ("M", FILMS)}}),
        ]
    )
    await world.set_up(linked=("wiki", "films"))

    result = await world.enrich(link=False)

    assert result.unanswered.keys() == {"films"}
    assert result.filled_by.keys() == {"wiki"}


async def test_a_value_the_person_changed_from_the_sources_is_not_a_difference() -> (
    None
):
    """Theirs was chosen over what the source gave, so it is not raised again."""
    world = _World(attributes={"length": 90})
    await world.set_up()
    async with world.uow as repos:
        scope = InMemoryAccessGuard().scope_for(ALICE)
        [link] = await repos.links.list_for_item(ITEM, scope=scope)
        link.record_fetch("wiki-1", {"length": value_hash(136)})
        await repos.links.save(link)
        await world.uow.commit()

    result = await world.enrich()

    assert "length" not in result.skipped
    assert (await world.item()).attributes["length"] == 90
