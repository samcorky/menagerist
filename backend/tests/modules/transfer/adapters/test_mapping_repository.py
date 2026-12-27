"""One contract for the in-memory and the Postgres saved mapping repositories."""

import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.transfer.adapters.persistence.in_memory_mapping_repository import (
    InMemorySavedMappingRepository,
)
from app.modules.transfer.adapters.persistence.mapping_repository import (
    SqlAlchemySavedMappingRepository,
)
from app.modules.transfer.domain.bundle import NameLookup
from app.modules.transfer.domain.saved_mapping import MappingSettings, SavedMapping
from app.modules.transfer.domain.tabular import (
    ColumnMapping,
    ConnectionColumn,
    ConnectionEnd,
    DayMonthOrder,
    ExtraField,
    ExtraFieldKind,
)
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ConflictError
from app.shared_kernel.paging import PageRequest

if TYPE_CHECKING:
    from app.modules.transfer.ports.mapping_repository import SavedMappingRepository

FULL = MappingSettings(
    mapping=(
        ColumnMapping(column="Title", target="name"),
        ColumnMapping(column="Cat. No.", target="catalogue"),
        ColumnMapping(
            column="Paper",
            target=None,
            extra=ExtraField(key="paper", title="Paper", kind=ExtraFieldKind.CHOICE),
        ),
    ),
    connections=(
        ConnectionColumn(
            column="Label",
            relationship_type="released_by",
            item_type="label",
            row_end=ConnectionEnd.SOURCE,
            on_missing=NameLookup.SKIP,
        ),
    ),
    list_separator=";",
    day_month_order=DayMonthOrder.MONTH_FIRST,
    key_field="catalogue",
)


@pytest.fixture(
    params=["memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def store(request: pytest.FixtureRequest) -> SavedMappingRepository:
    """Each implementation in turn."""
    if request.param == "memory":
        return InMemorySavedMappingRepository()
    return SqlAlchemySavedMappingRepository(request.getfixturevalue("db_session"))


@pytest.fixture
def me() -> ContentFilter:
    """A person no other test has written for."""
    return ContentFilter.of(uuid.uuid7())


def _mapping(owner: ContentFilter, name: str, item_type: str = "album") -> SavedMapping:
    assert owner.user_id is not None
    return SavedMapping.create(
        owner_id=owner.user_id, name=name, item_type=item_type, settings=FULL
    )


async def _names(
    store: SavedMappingRepository, scope: ContentFilter, **query: str
) -> list[str]:
    page = PageRequest(limit=10, sort="name")
    found = await store.list(scope=scope, page=page, **query)
    return [m.name for m in found.items]


async def test_a_mapping_reads_back_as_it_was_saved(
    store: SavedMappingRepository, me: ContentFilter
) -> None:
    """Every setting, and again once changed."""
    mapping = _mapping(me, "Discogs export")
    await store.add(mapping)
    found = await store.get(mapping.id, scope=me)
    assert found is not None
    assert (found.name, found.item_type, found.settings) == (
        "Discogs export",
        "album",
        FULL,
    )

    mapping.rename("Discogs CSV")
    mapping.replace_settings(MappingSettings(mapping=FULL.mapping[:1]))
    await store.save(mapping)
    found = await store.get(mapping.id, scope=me)
    assert found is not None
    assert (found.name, found.settings.mapping, found.settings.key_field) == (
        "Discogs CSV",
        FULL.mapping[:1],
        None,
    )


async def test_another_persons_mapping_is_not_found(
    store: SavedMappingRepository, me: ContentFilter
) -> None:
    """Nor listed."""
    theirs = _mapping(ContentFilter.of(uuid.uuid7()), "Theirs")
    await store.add(theirs)
    assert await store.get(theirs.id, scope=me) is None
    assert await _names(store, me) == []


async def test_a_name_is_used_once_per_item_type_ignoring_case(
    store: SavedMappingRepository, me: ContentFilter
) -> None:
    """Another type, or another person, may use it."""
    await store.add(_mapping(me, "Discogs export"))
    with pytest.raises(ConflictError, match="already have a mapping called"):
        await store.add(_mapping(me, "DISCOGS EXPORT"))
    await store.add(_mapping(me, "Discogs export", item_type="single"))
    await store.add(_mapping(ContentFilter.of(uuid.uuid7()), "Discogs export"))

    other = _mapping(me, "Other")
    await store.add(other)
    other.rename("discogs export")
    with pytest.raises(ConflictError):
        await store.save(other)


async def test_a_deleted_mapping_is_gone(
    store: SavedMappingRepository, me: ContentFilter
) -> None:
    """Deleting one that is not there does nothing."""
    mapping = _mapping(me, "Discogs export")
    await store.add(mapping)
    await store.delete(mapping.id)
    await store.delete(mapping.id)
    assert await store.get(mapping.id, scope=me) is None


async def test_the_list_keeps_one_type_or_a_name(
    store: SavedMappingRepository, me: ContentFilter
) -> None:
    """In name order, ignoring case."""
    for name, item_type in (("beta", "album"), ("Alpha", "album"), ("Gamma", "film")):
        await store.add(_mapping(me, name, item_type))

    assert await _names(store, me) == ["Alpha", "beta", "Gamma"]
    assert await _names(store, me, item_type="album") == ["Alpha", "beta"]
    assert await _names(store, me, q="AMM") == ["Gamma"]


async def test_every_mapping_or_one_types_is_read_at_once(
    store: SavedMappingRepository, me: ContentFilter
) -> None:
    """Unpaged, by id, and never another person's."""
    first = _mapping(me, "A")
    second = _mapping(me, "B", item_type="film")
    for mapping in (first, second, _mapping(ContentFilter.of(uuid.uuid7()), "C")):
        await store.add(mapping)

    every = await store.every(scope=me)
    films = await store.every(scope=me, item_type="film")

    assert [m.id for m in every] == [first.id, second.id]
    assert [m.id for m in films] == [second.id]
