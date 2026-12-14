"""Both area repositories keep, rename, list and forget areas alike."""

import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.graph.adapters.persistence.area_repository import (
    SqlAlchemyAreaRepository,
)
from app.modules.graph.adapters.persistence.in_memory_area_repository import (
    InMemoryAreaRepository,
)
from app.modules.graph.domain.area import Area
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from app.modules.graph.ports.area_repository import AreaRepository

ANN, BEN = uuid.UUID(int=1), uuid.UUID(int=2)
RING = ((-1.8, 50.7), (-1.3, 50.7), (-1.3, 51.0), (-1.8, 50.7))


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def areas(request: pytest.FixtureRequest) -> AreaRepository:
    """Either adapter, empty."""
    if request.param == "in_memory":
        return InMemoryAreaRepository()
    return SqlAlchemyAreaRepository(request.getfixturevalue("db_session"))


async def test_areas_come_back_by_name_and_only_to_their_owner(
    areas: AreaRepository,
) -> None:
    """The outline reads back as it was saved."""
    wood = Area.create(owner_id=ANN, name="wood", outline=((RING, RING), (RING,)))
    moor = Area.create(owner_id=ANN, name="Moor", outline=((RING,),))
    theirs = Area.create(owner_id=BEN, name="theirs", outline=((RING,),))
    for area in (wood, moor, theirs):
        await areas.add(area)
    scope = ContentFilter.of(ANN)

    listed = await areas.list(scope=scope)
    assert [a.name for a in listed] == ["Moor", "wood"]
    found = await areas.get(wood.id, scope=scope)
    assert found is not None
    assert found.outline == ((RING, RING), (RING,))
    assert await areas.get(theirs.id, scope=scope) is None

    wood.rename("Copse")
    await areas.save(wood)

    renamed = await areas.get(wood.id, scope=scope)
    assert renamed is not None
    assert (renamed.name, renamed.outline) == ("Copse", ((RING, RING), (RING,)))
    assert renamed.updated_at == wood.updated_at

    await areas.delete(wood.id)

    assert await areas.get(wood.id, scope=scope) is None
