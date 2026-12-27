"""Saving, listing, changing and deleting a person's column mappings."""

import uuid

import pytest

from app.modules.transfer.adapters.persistence.in_memory_import_repository import (
    InMemoryItemImportRepository,
)
from app.modules.transfer.adapters.persistence.in_memory_mapping_repository import (
    InMemorySavedMappingRepository,
)
from app.modules.transfer.adapters.persistence.in_memory_source_link_repository import (
    InMemorySourceLinkRepository,
)
from app.modules.transfer.adapters.persistence.unit_of_work import (
    create_in_memory_transfer_uow,
)
from app.modules.transfer.application.permissions import TransferPermission
from app.modules.transfer.application.saved_mappings import (
    CreateSavedMapping,
    CreateSavedMappingCommand,
    DeleteSavedMapping,
    GetSavedMapping,
    ListSavedMappings,
    ListSavedMappingsQuery,
    SavedMappingQuery,
    UpdateSavedMapping,
    UpdateSavedMappingCommand,
)
from app.modules.transfer.domain.errors import SavedMappingNotFoundError
from app.modules.transfer.domain.saved_mapping import MappingSettings
from app.modules.transfer.domain.tabular import ColumnMapping
from app.modules.transfer.ports.unit_of_work import TransferRepos
from app.shared_kernel.access import Requires
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB2), roles=frozenset({"member"}))
GUARD = InMemoryAccessGuard()
SETTINGS = MappingSettings(mapping=(ColumnMapping(column="Title", target="name"),))


class World:
    """The use cases over one set of in-memory repositories."""

    def __init__(self) -> None:
        self.repos = TransferRepos(
            links=InMemorySourceLinkRepository(),
            imports=InMemoryItemImportRepository(),
            mappings=InMemorySavedMappingRepository(),
        )
        uow = create_in_memory_transfer_uow(self.repos)
        self.create = CreateSavedMapping(uow, GUARD)
        self.update = UpdateSavedMapping(uow, GUARD)
        self.delete = DeleteSavedMapping(uow, GUARD)
        self.get = GetSavedMapping(self.repos, GUARD)
        self.list = ListSavedMappings(self.repos, GUARD)


@pytest.fixture
def world() -> World:
    """A fresh set of use cases."""
    return World()


async def _save(world: World, name: str, actor: Actor = ALICE) -> uuid.UUID:
    command = CreateSavedMappingCommand(name=name, item_type="album", settings=SETTINGS)
    return (await world.create.handle(command, actor)).id


async def test_a_mapping_is_saved_changed_and_deleted(world: World) -> None:
    """Each step reads back."""
    mapping_id = await _save(world, "Discogs export")
    keyed = MappingSettings(mapping=SETTINGS.mapping, key_field="catalogue")

    await world.update.handle(
        UpdateSavedMappingCommand(
            mapping_id=mapping_id, name="Discogs CSV", settings=keyed
        ),
        ALICE,
    )
    found = await world.get.handle(SavedMappingQuery(mapping_id=mapping_id), ALICE)
    assert (found.name, found.settings.key_field) == ("Discogs CSV", "catalogue")

    await world.update.handle(UpdateSavedMappingCommand(mapping_id=mapping_id), ALICE)
    await world.delete.handle(SavedMappingQuery(mapping_id=mapping_id), ALICE)
    with pytest.raises(SavedMappingNotFoundError):
        await world.get.handle(SavedMappingQuery(mapping_id=mapping_id), ALICE)


async def test_a_mapping_is_its_owners_alone(world: World) -> None:
    """Another person can neither see, change nor delete it."""
    mapping_id = await _save(world, "Discogs export")
    query = SavedMappingQuery(mapping_id=mapping_id)
    with pytest.raises(SavedMappingNotFoundError):
        await world.get.handle(query, BOB)
    with pytest.raises(SavedMappingNotFoundError):
        await world.update.handle(
            UpdateSavedMappingCommand(mapping_id=mapping_id, name="Mine"), BOB
        )
    with pytest.raises(SavedMappingNotFoundError):
        await world.delete.handle(query, BOB)
    listed = await world.list.handle(ListSavedMappingsQuery(), BOB)
    assert listed.items == []


async def test_the_list_keeps_one_item_type(world: World) -> None:
    """And a name."""
    await _save(world, "Discogs export")
    await world.create.handle(
        CreateSavedMappingCommand(
            name="Letterboxd", item_type="film", settings=SETTINGS
        ),
        ALICE,
    )
    listed = await world.list.handle(ListSavedMappingsQuery(item_type="film"), ALICE)
    assert [m.name for m in listed.items] == ["Letterboxd"]
    listed = await world.list.handle(ListSavedMappingsQuery(q="discogs"), ALICE)
    assert [m.name for m in listed.items] == ["Discogs export"]


def test_keeping_mappings_needs_the_import_permission() -> None:
    """Keeping a mapping is part of importing, so whoever may import may keep one."""
    needed = Requires(TransferPermission.BUNDLE_IMPORT)
    for use_case in (
        CreateSavedMapping,
        UpdateSavedMapping,
        DeleteSavedMapping,
        GetSavedMapping,
        ListSavedMappings,
    ):
        assert use_case.access == needed
