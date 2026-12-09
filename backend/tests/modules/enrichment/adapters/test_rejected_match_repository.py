"""One contract for every rejected match repository: in memory and Postgres."""

import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.enrichment.adapters.persistence import (
    in_memory_rejected_match_repository as in_memory,
)
from app.modules.enrichment.adapters.persistence.rejected_match_repository import (
    SqlAlchemyRejectedMatchRepository,
)
from app.modules.enrichment.domain.rejected_match import RejectedMatch
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.enrichment.ports.rejected_match_repository import (
        RejectedMatchRepository,
    )

ME, YOU = uuid.uuid4(), uuid.uuid4()
ITEM, OTHER_ITEM = uuid.uuid4(), uuid.uuid4()


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def repository(request: pytest.FixtureRequest) -> RejectedMatchRepository:
    """Each implementation, empty."""
    if request.param == "in_memory":
        return in_memory.InMemoryRejectedMatchRepository()
    session: AsyncSession = request.getfixturevalue("db_session")
    return SqlAlchemyRejectedMatchRepository(session)


def _rejection(
    owner: uuid.UUID = ME, item: uuid.UUID = ITEM, external_id: str = "OL1A"
) -> RejectedMatch:
    return RejectedMatch.create(
        owner, item, "open_library", "author", external_id, "Dimitri Andreas", "b. 1961"
    )


async def test_a_rejection_is_read_back(repository: RejectedMatchRepository) -> None:
    """Everything stored comes back."""
    rejection = _rejection()
    await repository.add(rejection)

    found = await repository.get(
        ITEM, "open_library", "OL1A", scope=ContentFilter.of(ME)
    )

    assert found is not None
    assert (found.id, found.owner_id, found.kind) == (rejection.id, ME, "author")
    assert (found.title, found.detail) == ("Dimitri Andreas", "b. 1961")


async def test_ruling_the_same_record_out_twice_keeps_one(
    repository: RejectedMatchRepository,
) -> None:
    """The second is ignored rather than refused."""
    await repository.add(_rejection())
    await repository.add(_rejection())

    found = await repository.list_for_item(ITEM, scope=ContentFilter.of(ME))

    assert len(found) == 1


async def test_another_persons_rejections_are_not_seen(
    repository: RejectedMatchRepository,
) -> None:
    """Reading is scoped to the owner."""
    await repository.add(_rejection())

    assert await repository.list_for_item(ITEM, scope=ContentFilter.of(YOU)) == []
    assert (
        await repository.get(ITEM, "open_library", "OL1A", scope=ContentFilter.of(YOU))
        is None
    )


async def test_the_list_is_the_items_own_newest_first(
    repository: RejectedMatchRepository,
) -> None:
    """Rejections for other items are left out."""
    first, second = _rejection(external_id="OL1A"), _rejection(external_id="OL2A")
    await repository.add(first)
    await repository.add(second)
    await repository.add(_rejection(item=OTHER_ITEM))

    found = await repository.list_for_item(ITEM, scope=ContentFilter.of(ME))

    assert [r.id for r in found] == [second.id, first.id]


async def test_a_removed_rejection_is_gone(
    repository: RejectedMatchRepository,
) -> None:
    """Removing lets the record be offered again."""
    rejection = _rejection()
    await repository.add(rejection)

    await repository.remove(rejection)

    assert await repository.list_for_item(ITEM, scope=ContentFilter.of(ME)) == []


async def test_purging_an_item_drops_only_its_rejections(
    repository: RejectedMatchRepository,
) -> None:
    """Another item's rejections stay."""
    await repository.add(_rejection())
    await repository.add(_rejection(item=OTHER_ITEM))

    await repository.purge_for_item(ITEM)

    scope = ContentFilter.of(ME)
    assert await repository.list_for_item(ITEM, scope=scope) == []
    assert len(await repository.list_for_item(OTHER_ITEM, scope=scope)) == 1
