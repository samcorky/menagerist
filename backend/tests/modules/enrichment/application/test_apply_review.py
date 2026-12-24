"""Applying the fields a person ticked in a review."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import cast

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
from app.modules.enrichment.application.apply_review import (
    AcceptedField,
    ApplyResult,
    ApplyReview,
    ApplyReviewCommand,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.record_link_history import record_link
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.application.undo_review import (
    UndoResult,
    UndoReview,
    UndoReviewCommand,
)
from app.modules.enrichment.domain import link_history
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    ProviderDisabledError,
    SourceNotUsedError,
    StorageNotAllowedError,
    UndoUnavailableError,
)
from app.modules.enrichment.domain.link_history import LinkAction, LinkChange, Origin
from app.modules.enrichment.domain.new_fields import NewField
from app.modules.enrichment.domain.provider import (
    EnrichedRecord,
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
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ForbiddenError, StaleVersionError, ValidationError
from app.shared_kernel.field_hash import value_hash
from app.shared_kernel.short_lived_store import (
    InMemoryShortLivedStore,
    ShortLivedStore,
    ShortLivedStoreError,
)

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB0), roles=frozenset({"member"}))
PARENT = TypeRef(id=uuid.uuid4(), slug="media", parent_id=None, field_keys=frozenset())
FILM = TypeRef(
    id=uuid.uuid4(), slug="film", parent_id=PARENT.id, field_keys=frozenset()
)
ITEM = uuid.uuid4()
OTHER_ITEM = uuid.uuid4()
VERSION = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
FIELDS = {
    "name": FieldInfo(kind=TargetKind.TEXT, label="Name"),
    "description": FieldInfo(kind=TargetKind.LONGTEXT, label="Description"),
    "tags": FieldInfo(kind=TargetKind.TAGS, label="Tags"),
    "year": FieldInfo(kind=TargetKind.PARTIAL_DATE, label="Year"),
}
INFO = ProviderInfo(
    key="films", label="Film database", kinds=(RecordKind(key="movie", label="Movies"),)
)
RECORD = {
    "title": "The Matrix",
    "year": 1999,
    "genres": ["Sci-fi", "Action"],
    "plot": "A hacker learns the truth.",
}
SCOPE = ContentFilter.of(ALICE.id)


class _World:
    """The use case over in-memory adapters; Alice's film item is a subtype of media."""

    def __init__(
        self,
        info: ProviderInfo = INFO,
        *,
        enabled: bool = True,
        guard: InMemoryAccessGuard | None = None,
        store: object | None = None,
    ) -> None:
        self.provider = InMemoryEnrichmentProvider(
            info,
            {"movie": {"m1": ("The Matrix", RECORD), "m2": ("Other", {"year": 2001})}},
        )
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
            history=InMemoryLinkHistory(),
        )
        item_types = InMemoryItemTypes()
        for type_ref in (PARENT, FILM):
            item_types.add_type(ALICE.id, type_ref)
        item_types.add_item(ALICE.id, ITEM, ItemType(type=FILM))
        item_types.add_item(ALICE.id, OTHER_ITEM, ItemType(type=FILM))
        self.items = InMemoryItemFields()
        self.store = store or InMemoryShortLivedStore()
        self.items.add(
            ALICE.id,
            ITEM,
            ItemSnapshot(
                name="Matrix",
                description=None,
                tags=["film"],
                attributes={},
                version=VERSION,
                fields=FIELDS,
            ),
        )
        self.items.add(
            ALICE.id,
            OTHER_ITEM,
            ItemSnapshot(
                name="Other",
                description=None,
                tags=[],
                attributes={},
                version=VERSION,
                fields=FIELDS,
            ),
        )
        self.uow = create_in_memory_enrichment_uow(self.repos)
        guard = guard or InMemoryAccessGuard()
        self.use_case = ApplyReview(
            self.uow,
            guard,
            ProviderRegistry([self.provider]),
            InMemoryProviderSettings(["films"] if enabled else []),
            item_types,
            self.items,
            self.store,  # type: ignore[arg-type]
        )
        self.undoer = UndoReview(
            self.uow,
            guard,
            self.items,
            self.store,  # type: ignore[arg-type]
            InMemoryItemPictures(),
        )

    async def set_up(
        self, mapping: dict[str, str] | None = None, *, on: TypeRef = FILM
    ) -> None:
        await self.repos.type_sources.replace_for_type(
            on.id,
            [TypeSource.create(ALICE.id, on.id, "films", "movie", mapping or {})],
            owner_id=ALICE.id,
        )

    async def apply(
        self,
        *fields: tuple[str, str],
        external_id: str = "m1",
        version: datetime = VERSION,
        mapping: dict[str, str] | None = None,
        actor: Actor = ALICE,
        new_fields: list[NewField] | None = None,
    ) -> ApplyResult:
        return await self.use_case.handle(
            ApplyReviewCommand(
                item_id=ITEM,
                provider="films",
                external_id=external_id,
                version=version,
                fields=[AcceptedField(source_field=s, target=t) for s, t in fields],
                mapping=mapping or {},
                new_fields=new_fields or [],
            ),
            actor,
        )

    async def undo(
        self,
        undo_id: str | None,
        *,
        item_id: uuid.UUID = ITEM,
        actor: Actor = ALICE,
    ) -> UndoResult:
        assert undo_id is not None
        return await self.undoer.handle(
            UndoReviewCommand(item_id=item_id, undo_id=undo_id), actor
        )

    async def item(self) -> ItemSnapshot:
        found = await self.items.get(ITEM, scope=SCOPE)
        assert found is not None
        return found

    async def link(self) -> EnrichmentLink | None:
        return await self.repos.links.get_for_item(ITEM, "films", scope=SCOPE)


def test_applying_writes_to_the_item_so_it_needs_the_write_permission() -> None:
    """Changing an item is gated apart from reading what a source has."""
    assert ApplyReview.access == Content(EnrichmentPermission.SOURCE_WRITE)


async def test_only_the_ticked_fields_are_written() -> None:
    """The title and the year are accepted; the plot and genres are left alone."""
    world = _World()
    await world.set_up()

    result = await world.apply(("title", "name"), ("year", "year"))

    item = await world.item()
    assert (item.name, item.attributes) == ("The Matrix", {"year": "1999"})
    assert (item.description, item.tags) == (None, ["film"])
    assert result.version == item.version
    assert result.applied == ["title", "year"]


async def test_tags_are_added_to_the_items_own() -> None:
    """Subjects join the tags the item has."""
    world = _World()
    await world.set_up()

    await world.apply(("genres", "tags"))

    assert (await world.item()).tags == ["film", "Sci-fi", "Action"]


async def test_applying_to_an_unlinked_item_links_it_with_the_digests() -> None:
    """The apply is the match: the link keeps what was applied, as digests."""
    world = _World()
    await world.set_up()

    await world.apply(("title", "name"), ("year", "year"))

    link = await world.link()
    assert link is not None
    assert (link.kind, link.external_id) == ("movie", "m1")
    assert link.fields == {
        "title": value_hash("The Matrix"),
        "year": value_hash("1999"),
    }


def _recorded(world: _World) -> list[LinkChange]:
    history = world.repos.history
    assert isinstance(history, InMemoryLinkHistory)
    return [change for change, _ in history.recorded]


async def test_the_match_an_apply_makes_is_recorded_in_the_items_history() -> None:
    """The link is added with all it keeps, from the person's own apply."""
    world = _World()
    await world.set_up()

    await world.apply(("title", "name"))

    (change,) = _recorded(world)
    assert (change.action, change.provider, change.item_id) == (
        LinkAction.ADDED,
        "films",
        ITEM,
    )
    assert change.owner_id == ALICE.id
    group = world.items.groups[-1]
    assert group is not None
    assert change.origin == Origin(cause="enrichment", group_id=group)
    assert change.changes["external_id"] == {"new": "m1"}
    assert change.changes["fields.title"] == {"new": value_hash("The Matrix")}


async def test_applying_again_records_only_what_changed_on_the_link() -> None:
    """The second apply adds a digest; the id and kind were already there."""
    world = _World()
    await world.set_up()
    await world.apply(("title", "name"))
    item = await world.item()

    await world.apply(("year", "year"), version=item.version)

    _, second = _recorded(world)
    assert second.action is LinkAction.UPDATED
    assert second.changes["fields.year"] == {"new": value_hash("1999")}
    assert "external_id" not in second.changes


async def test_an_apply_that_leaves_the_link_as_it_was_records_nothing() -> None:
    """Nothing differs, so there is nothing to put in the history."""
    world = _World()
    await world.set_up()
    await world.apply(("title", "name"))
    link = await world.link()
    assert link is not None
    before = len(_recorded(world))

    await record_link(world.repos, ALICE, link_history.updated(link.state(), link))

    assert len(_recorded(world)) == before


async def test_a_value_the_item_already_holds_is_recorded_as_given_without_a_tick() -> (
    None
):
    """A source that states what the item has shows as a match for it; others do not."""
    world = _World()
    await world.set_up()
    world.items.add(
        ALICE.id,
        ITEM,
        ItemSnapshot(
            name="Matrix",
            description=str(RECORD["plot"]),
            tags=["film"],
            attributes={},
            version=VERSION,
            fields=FIELDS,
        ),
    )

    await world.apply(
        ("year", "year"),
        mapping={
            "year": "year",
            "plot": "description",
            "title": "name",
            "genres": "tags",
            "unstated": "description",
        },
    )

    link = await world.link()
    assert link is not None
    # The plot is the item's description already; the title differs from the name, a
    # list is not a single value, and a field the item lacks is skipped.
    assert link.fields == {
        "year": value_hash("1999"),
        "plot": value_hash(RECORD["plot"]),
    }


async def test_applying_keeps_the_ids_other_sources_share() -> None:
    """The apply is the match, so it keeps the record's shared ids too."""
    world = _World()
    world.provider.identifiers = {"m1": ("imdb:tt0133093",)}
    await world.set_up()

    await world.apply(("title", "name"))

    link = await world.link()
    assert link is not None
    assert link.identifiers == ("imdb:tt0133093",)


async def test_applying_again_adds_to_the_digests_of_the_same_record() -> None:
    """Fields applied before keep theirs."""
    world = _World()
    await world.set_up()
    await world.apply(("title", "name"))
    item = await world.item()

    await world.apply(("year", "year"), version=item.version)

    link = await world.link()
    assert link is not None
    assert set(link.fields) == {"title", "year"}


async def test_applying_from_another_record_starts_the_history_over() -> None:
    """Digests of another record say nothing about this one."""
    world = _World()
    await world.set_up()
    await world.apply(("title", "name"))
    item = await world.item()

    await world.apply(("year", "year"), external_id="m2", version=item.version)

    link = await world.link()
    assert link is not None
    assert (link.external_id, set(link.fields)) == ("m2", {"year"})


async def test_a_record_the_source_has_renumbered_is_followed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The link keeps the id the source answers with."""
    world = _World()
    await world.set_up()
    await world.repos.links.add(
        EnrichmentLink.create(ALICE.id, ITEM, "films", "movie", "m1", {"title": "h"})
    )

    async def merged(kind: str, external_id: str) -> EnrichedRecord:
        return EnrichedRecord(external_id="m9", kind=kind, fields=RECORD)

    monkeypatch.setattr(world.provider, "fetch", merged)

    await world.apply(("year", "year"))

    link = await world.link()
    assert link is not None
    assert (link.external_id, set(link.fields)) == ("m9", {"title", "year"})


async def test_where_fields_went_is_remembered_on_the_types_source() -> None:
    """The ticked targets and the unticked ones the person changed are saved."""
    world = _World()
    await world.set_up({"plot": "description"})

    await world.apply(("title", "name"), mapping={"genres": "tags"})

    scope = InMemoryAccessGuard().scope_for(ALICE)
    [source] = await world.repos.type_sources.list_for_type(FILM.id, scope=scope)
    assert source.mapping == {"plot": "description", "title": "name", "genres": "tags"}


async def test_a_source_the_type_inherits_is_remembered_on_the_parent() -> None:
    """The choice goes where the source is defined, so the subtypes share it."""
    world = _World()
    await world.set_up(on=PARENT)

    await world.apply(("title", "name"))

    scope = InMemoryAccessGuard().scope_for(ALICE)
    [source] = await world.repos.type_sources.list_for_type(PARENT.id, scope=scope)
    assert source.mapping == {"title": "name"}
    assert await world.repos.type_sources.list_for_type(FILM.id, scope=scope) == []


async def test_a_stale_version_writes_nothing_and_asks_nothing_of_the_source() -> None:
    """The item moved on since the review was made (Review Focus 2)."""
    world = _World()
    await world.set_up()

    with pytest.raises(StaleVersionError):
        await world.apply(("title", "name"), version=datetime(2026, 1, 1, tzinfo=UTC))

    assert (await world.item()).name == "Matrix"
    assert await world.link() is None
    assert world.provider.calls == 0


@pytest.mark.parametrize(
    "fields",
    [
        [],
        [("title", "nowhere")],
        [("missing", "name")],
        [("title", "name"), ("plot", "name")],
        [("genres", "year")],
    ],
    ids=[
        "nothing",
        "unknown target",
        "unknown source field",
        "same target twice",
        "value that does not fit",
    ],
)
async def test_a_bad_selection_is_refused_before_anything_is_written(
    fields: list[tuple[str, str]],
) -> None:
    """A person can only apply what the review showed could be applied."""
    world = _World()
    await world.set_up()

    with pytest.raises(ValidationError):
        await world.apply(*fields)

    assert (await world.item()).name == "Matrix"
    assert await world.link() is None


async def test_a_remembered_choice_must_name_a_field_the_item_has() -> None:
    """The same rule for the mapping that is saved."""
    world = _World()
    await world.set_up()

    with pytest.raises(ValidationError):
        await world.apply(("title", "name"), mapping={"plot": "nowhere"})

    assert (await world.item()).name == "Matrix"


async def test_a_source_that_is_off_or_not_used_by_the_type_is_refused() -> None:
    """Nothing is asked of it and nothing is written."""
    off = _World(enabled=False)
    await off.set_up()
    unused = _World()

    with pytest.raises(ProviderDisabledError):
        await off.apply(("title", "name"))
    with pytest.raises(SourceNotUsedError):
        await unused.apply(("title", "name"))
    assert off.provider.calls == unused.provider.calls == 0


async def test_a_source_that_allows_no_storage_cannot_be_applied() -> None:
    """Its terms do not let its values be kept on the item."""
    info = ProviderInfo(
        key="films",
        label="Film database",
        storage_allowed=False,
        kinds=(RecordKind(key="movie", label="Movies"),),
    )
    world = _World(info)
    await world.set_up()

    with pytest.raises(StorageNotAllowedError):
        await world.apply(("title", "name"))

    assert (await world.item()).name == "Matrix"


async def test_a_source_that_fails_leaves_the_item_untouched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A record that has gone, or a source that is down, writes nothing."""
    world = _World()
    await world.set_up()

    async def down(kind: str, external_id: str) -> None:
        raise OSError("down")

    monkeypatch.setattr(world.provider, "fetch", down)

    with pytest.raises(OSError, match="down"):
        await world.apply(("title", "name"))

    assert (await world.item()).name == "Matrix"
    assert await world.link() is None


async def test_another_persons_item_is_not_found() -> None:
    """Bob cannot apply anything to Alice's items."""
    world = _World()
    await world.set_up()

    with pytest.raises(ItemNotFoundError):
        await world.apply(("title", "name"), actor=BOB)


async def test_the_guard_runs_first() -> None:
    """Without the permission nothing is read or written."""
    world = _World(guard=InMemoryAccessGuard(deny=True))

    with pytest.raises(ForbiddenError):
        await world.apply(("title", "name"))


class _DownStore:
    """A store that is not there: every call fails."""

    async def put(self, *args: object, **kwargs: object) -> None:
        raise ShortLivedStoreError("down")

    async def get(self, *args: object, **kwargs: object) -> None:
        raise ShortLivedStoreError("down")

    async def delete(self, *args: object, **kwargs: object) -> None:
        raise ShortLivedStoreError("down")


class _TooBigStore(_DownStore):
    """A store that refuses a value as too large."""

    async def put(self, *args: object, **kwargs: object) -> None:
        raise ValueError("too large")


def test_undoing_writes_to_the_item_so_it_needs_the_write_permission() -> None:
    """The same permission as applying."""
    assert UndoReview.access == Content(EnrichmentPermission.SOURCE_WRITE)


async def test_applying_returns_a_way_to_undo_it() -> None:
    """The token is not the values: those are kept on the server."""
    world = _World()
    await world.set_up()

    result = await world.apply(("title", "name"))

    assert isinstance(result.undo_id, str)
    assert len(result.undo_id) >= 16
    assert "Matrix" not in result.undo_id


@pytest.mark.parametrize("store", [_DownStore(), _TooBigStore()])
async def test_an_apply_still_succeeds_when_the_undo_cannot_be_kept(
    store: object,
) -> None:
    """Undo is a convenience: its absence never blocks the apply."""
    world = _World(store=store)
    await world.set_up()

    result = await world.apply(("title", "name"))

    assert result.undo_id is None
    assert (await world.item()).name == "The Matrix"


async def test_undoing_puts_the_item_back_and_forgets_the_match_it_made() -> None:
    """Name, tags and details return, and a link the apply created is removed."""
    world = _World()
    await world.set_up()
    result = await world.apply(("title", "name"), ("year", "year"), ("genres", "tags"))

    undone = await world.undo(result.undo_id)

    item = await world.item()
    assert (item.name, item.tags, item.attributes) == ("Matrix", ["film"], {})
    assert item.version == undone.version
    assert await world.link() is None
    added, removed = _recorded(world)
    assert (added.action, removed.action) == (LinkAction.ADDED, LinkAction.REMOVED)
    assert removed.origin == Origin(cause="undo")


async def test_undoing_puts_a_link_back_as_it_was() -> None:
    """An earlier match and its digests return."""
    world = _World()
    await world.set_up()
    earlier = EnrichmentLink.create(
        ALICE.id, ITEM, "films", "movie", "m1", {"title": "h-old"}
    )
    await world.repos.links.add(earlier)
    result = await world.apply(("year", "year"))

    await world.undo(result.undo_id)

    link = await world.link()
    assert link is not None
    assert (link.external_id, link.fields) == ("m1", {"title": "h-old"})
    updated, put_back = _recorded(world)
    assert updated.changes["fields.year"] == {"new": value_hash("1999")}
    assert put_back.action is LinkAction.UPDATED
    assert put_back.origin == Origin(cause="undo")
    assert put_back.changes["fields.year"] == {"old": value_hash("1999")}


async def test_undoing_restores_a_link_the_person_removed_in_between() -> None:
    """The match comes back as it was, and an unlinked one stays unlinked."""
    world = _World()
    await world.set_up()
    await world.repos.links.add(
        EnrichmentLink.create(ALICE.id, ITEM, "films", "movie", "m1", {"title": "h"})
    )
    result = await world.apply(("year", "year"))
    link = await world.link()
    assert link is not None
    await world.repos.links.remove(link)

    await world.undo(result.undo_id)

    restored = await world.link()
    assert restored is not None
    assert restored.fields == {"title": "h"}
    assert _recorded(world)[-1].action is LinkAction.ADDED
    assert _recorded(world)[-1].origin == Origin(cause="undo")


async def test_undoing_when_the_match_it_made_has_gone_is_quiet() -> None:
    """Nothing to remove is not an error."""
    world = _World()
    await world.set_up()
    result = await world.apply(("year", "year"))
    link = await world.link()
    assert link is not None
    await world.repos.links.remove(link)

    await world.undo(result.undo_id)

    assert await world.link() is None


async def test_undoing_an_item_that_changed_since_is_refused() -> None:
    """The person edited it after applying, so nothing is put back (Review Focus 2)."""
    world = _World()
    await world.set_up()
    result = await world.apply(("title", "name"))
    item = await world.item()
    await world.items.write(
        ITEM,
        ItemChanges(name="My edit", description=None, tags=None, attributes=None),
        expected_version=item.version,
        actor=ALICE,
    )

    with pytest.raises(StaleVersionError):
        await world.undo(result.undo_id)

    assert (await world.item()).name == "My edit"


async def test_an_undo_can_be_used_once() -> None:
    """Undoing twice is refused the second time."""
    world = _World()
    await world.set_up()
    result = await world.apply(("title", "name"))
    await world.undo(result.undo_id)

    with pytest.raises(UndoUnavailableError):
        await world.undo(result.undo_id)


async def test_an_undo_runs_out_after_an_hour() -> None:
    """The record is kept for a short while only."""
    world = _World()
    await world.set_up()
    with time_machine.travel(datetime(2026, 11, 30, 12, 0, tzinfo=UTC), tick=False):
        result = await world.apply(("title", "name"))

    with (
        time_machine.travel(datetime(2026, 11, 30, 13, 1, tzinfo=UTC), tick=False),
        pytest.raises(UndoUnavailableError),
    ):
        await world.undo(result.undo_id)

    assert (await world.item()).name == "The Matrix"


async def test_an_undo_for_another_item_or_person_or_nothing_is_unavailable() -> None:
    """A token only works for the item and the person it was made for."""
    world = _World()
    await world.set_up()
    result = await world.apply(("title", "name"))

    with pytest.raises(UndoUnavailableError):
        await world.undo(result.undo_id, item_id=OTHER_ITEM)
    with pytest.raises(UndoUnavailableError):
        await world.undo("no-such-token")
    with pytest.raises(ItemNotFoundError):
        await world.undo(result.undo_id, actor=BOB)

    assert (await world.item()).name == "The Matrix"


async def test_undoing_when_the_store_is_down_is_unavailable() -> None:
    """A store that cannot be read is no undo."""
    world = _World()
    await world.set_up()
    result = await world.apply(("title", "name"))
    down = cast("ShortLivedStore", _DownStore())
    world.undoer = UndoReview(
        world.uow, InMemoryAccessGuard(), world.items, down, InMemoryItemPictures()
    )

    with pytest.raises(UndoUnavailableError):
        await world.undo(result.undo_id)


async def test_the_guard_runs_first_when_undoing() -> None:
    """Without the permission nothing is read or written."""
    world = _World(guard=InMemoryAccessGuard(deny=True))

    with pytest.raises(ForbiddenError):
        await world.undo("anything")


async def test_remembering_where_fields_went_leaves_the_types_other_sources_alone() -> (
    None
):
    """Only the source that was applied from has its mapping changed."""
    world = _World()
    other = TypeSource.create(ALICE.id, FILM.id, "books", "book", {"isbn": "name"})
    await world.repos.type_sources.replace_for_type(
        FILM.id,
        [TypeSource.create(ALICE.id, FILM.id, "films", "movie", {}), other],
        owner_id=ALICE.id,
    )

    await world.apply(("title", "name"))

    scope = InMemoryAccessGuard().scope_for(ALICE)
    stored = {
        s.provider: s.mapping
        for s in await world.repos.type_sources.list_for_type(FILM.id, scope=scope)
    }
    assert stored == {"films": {"title": "name"}, "books": {"isbn": "name"}}


async def test_a_choice_of_the_items_own_field_stays_on_its_match() -> None:
    """The type, whose other items lack the field, learns nothing of it."""
    world = _World()
    await world.set_up()
    item = await world.item()
    fields = {**FIELDS, "note": FieldInfo(kind=TargetKind.TEXT, label="Note", own=True)}
    world.items.add(ALICE.id, ITEM, replace(item, fields=fields))

    await world.apply(("plot", "note"), ("year", "year"), mapping={"plot": "note"})

    link = await world.link()
    assert link is not None
    assert link.own_mapping == {"plot": "note"}
    (source,) = await world.repos.type_sources.list_for_type(FILM.id, scope=SCOPE)
    assert source.mapping == {"year": "year"}


async def test_a_field_can_be_added_to_the_item_as_it_is_applied() -> None:
    """For one source reviewed on its own."""
    world = _World()
    await world.set_up()
    plot = NewField(key="story", label="Story", kind=TargetKind.LONGTEXT)

    await world.apply(("plot", "story"), new_fields=[plot])

    item = await world.item()
    assert item.attributes == {"story": "A hacker learns the truth."}
    link = await world.link()
    assert link is not None
    assert link.own_mapping == {"plot": "story"}
