"""Keeping, reading, renaming and deleting areas, each person their own."""

import uuid

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)
from app.modules.graph.application.create_area import CreateArea, CreateAreaCommand
from app.modules.graph.application.delete_area import DeleteArea, DeleteAreaCommand
from app.modules.graph.application.get_area import GetArea, GetAreaQuery
from app.modules.graph.application.list_areas import ListAreas, ListAreasQuery
from app.modules.graph.application.rename_area import RenameArea, RenameAreaCommand
from app.modules.graph.domain.area import (
    MAX_AREAS,
    AreaLimitError,
    AreaNotFoundError,
    InvalidAreaError,
)
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

RING = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 0.0))
ANN = Actor(id=uuid.UUID(int=1), roles=frozenset({"member"}))
BEN = Actor(id=uuid.UUID(int=2), roles=frozenset({"member"}))


async def test_an_area_is_kept_for_the_person_who_saved_it() -> None:
    """Nobody else can read or delete it."""
    repos = build_in_memory_graph_repos()
    uow = create_in_memory_graph_uow(repos)
    guard = InMemoryAccessGuard()
    create = CreateArea(uow, guard)
    wood = await create.handle(CreateAreaCommand(name="Wood", outline=((RING,),)), ANN)
    await create.handle(CreateAreaCommand(name="Moor", outline=((RING,),)), ANN)
    get = GetArea(repos, guard)
    delete = DeleteArea(uow, guard)

    listed = await ListAreas(repos, guard).handle(ListAreasQuery(), ANN)
    assert [a.name for a in listed] == ["Moor", "Wood"]
    assert await ListAreas(repos, guard).handle(ListAreasQuery(), BEN) == []
    assert await get.handle(GetAreaQuery(area_id=wood.id), ANN) == wood
    with pytest.raises(AreaNotFoundError):
        await get.handle(GetAreaQuery(area_id=wood.id), BEN)
    with pytest.raises(AreaNotFoundError):
        await delete.handle(DeleteAreaCommand(area_id=wood.id), BEN)

    await delete.handle(DeleteAreaCommand(area_id=wood.id), ANN)

    with pytest.raises(AreaNotFoundError):
        await get.handle(GetAreaQuery(area_id=wood.id), ANN)


async def test_saving_and_deleting_are_committed() -> None:
    """The in-memory adapter keeps writes either way, so the commit is checked."""
    repos = build_in_memory_graph_repos()
    guard = InMemoryAccessGuard()
    saving = create_in_memory_graph_uow(repos)
    area = await CreateArea(saving, guard).handle(
        CreateAreaCommand(name="Wood", outline=((RING,),)), ANN
    )
    deleting = create_in_memory_graph_uow(repos)
    await DeleteArea(deleting, guard).handle(DeleteAreaCommand(area_id=area.id), ANN)

    assert getattr(saving, "committed", False)
    assert getattr(deleting, "committed", False)


async def test_an_area_is_renamed_by_its_owner_alone() -> None:
    """The new name is tidied and checked like the first, and committed."""
    repos = build_in_memory_graph_repos()
    guard = InMemoryAccessGuard()
    area = await CreateArea(create_in_memory_graph_uow(repos), guard).handle(
        CreateAreaCommand(name="Wood", outline=((RING,),)), ANN
    )
    uow = create_in_memory_graph_uow(repos)
    rename = RenameArea(uow, guard)

    with pytest.raises(AreaNotFoundError):
        await rename.handle(RenameAreaCommand(area_id=area.id, name="Mine"), BEN)
    with pytest.raises(InvalidAreaError):
        await rename.handle(RenameAreaCommand(area_id=area.id, name="  "), ANN)

    unchanged = await rename.handle(RenameAreaCommand(area_id=area.id, name=None), ANN)
    assert unchanged.name == "Wood"

    await rename.handle(RenameAreaCommand(area_id=area.id, name=" Copse "), ANN)

    assert getattr(uow, "committed", False)
    found = await GetArea(repos, guard).handle(GetAreaQuery(area_id=area.id), ANN)
    assert found.name == "Copse"


async def test_a_person_keeps_only_so_many() -> None:
    """Enough to list without paging."""
    repos = build_in_memory_graph_repos()
    create = CreateArea(create_in_memory_graph_uow(repos), InMemoryAccessGuard())
    for number in range(MAX_AREAS):
        command = CreateAreaCommand(name=f"a{number}", outline=((RING,),))
        await create.handle(command, ANN)

    with pytest.raises(AreaLimitError):
        await create.handle(CreateAreaCommand(name="more", outline=((RING,),)), ANN)
