"""One contract for every finding repository: in memory and Postgres."""

import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.enrichment.adapters.persistence import (
    in_memory_collection_finding_repository as in_memory,
)
from app.modules.enrichment.adapters.persistence.collection_finding_repository import (
    SqlAlchemyCollectionFindingRepository,
)
from app.modules.enrichment.domain.collection_finding import (
    CollectionFinding,
    CollectionFindingKind,
    MissingRecord,
)
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.enrichment.ports.collection_finding_repository import (
        CollectionFindingRepository,
    )

ME, YOU = uuid.uuid4(), uuid.uuid4()
MINE, YOURS = ContentFilter.of(ME), ContentFilter.of(YOU)


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def repository(request: pytest.FixtureRequest) -> CollectionFindingRepository:
    """Each implementation, empty."""
    if request.param == "in_memory":
        return in_memory.InMemoryCollectionFindingRepository()
    session: AsyncSession = request.getfixturevalue("db_session")
    return SqlAlchemyCollectionFindingRepository(session)


def _finding(
    owner: uuid.UUID = ME, hub: str = "c1", *, have: int = 2, total: int = 4
) -> CollectionFinding:
    return CollectionFinding.create(
        owner,
        provider="tmdb",
        hub_kind="collection",
        hub_id=hub,
        hub_title="The Matrix Collection",
        group_label="Films",
        work_kind="movie",
        have=have,
        total=total,
        at_least=False,
        missing=(
            MissingRecord(
                external_id="m3",
                title="Revolutions",
                details=("2003",),
                image="m3",
                url="https://example.org/m3",
            ),
        ),
        owned_item_ids=(uuid.UUID(int=1), uuid.UUID(int=2)),
    )


async def test_a_finding_is_read_back_whole(
    repository: CollectionFindingRepository,
) -> None:
    """Everything stored comes back, by id and by what makes it the same finding."""
    finding = _finding()
    await repository.add(finding)

    by_id = await repository.get(finding.id, scope=MINE)
    by_key = await repository.get_by_key(
        "tmdb", "collection", "c1", "movie", scope=MINE
    )

    assert by_id is not None
    assert by_key is not None
    assert by_key.id == finding.id
    assert (by_id.owner_id, by_id.kind, by_id.hub_title) == (
        ME,
        finding.kind,
        "The Matrix Collection",
    )
    assert (by_id.have, by_id.total, by_id.at_least) == (2, 4, False)
    assert by_id.missing == finding.missing
    assert by_id.owned_item_ids == finding.owned_item_ids
    assert by_id.dismissed_at is None


async def test_a_connection_finding_keeps_its_item(
    repository: CollectionFindingRepository,
) -> None:
    """The item and kind of a connection survive storage."""
    item = uuid.uuid4()
    finding = _finding()
    finding.kind = CollectionFindingKind.CONNECTION
    finding.item_id = item
    await repository.add(finding)

    saved = await repository.get(finding.id, scope=MINE)

    assert saved is not None
    assert (saved.kind, saved.item_id) == (CollectionFindingKind.CONNECTION, item)


async def test_a_change_is_saved_and_a_finding_can_be_removed(
    repository: CollectionFindingRepository,
) -> None:
    """Refreshing and dismissing persist; removing ends it."""
    finding = _finding()
    await repository.add(finding)
    finding.refresh(
        hub_title="Matrix",
        have=3,
        total=4,
        at_least=True,
        missing=(),
        owned_item_ids=(),
    )
    finding.dismiss(finding.updated_at)
    await repository.save(finding)

    saved = await repository.get(finding.id, scope=MINE)
    assert saved is not None
    assert (saved.hub_title, saved.have, saved.at_least, saved.missing) == (
        "Matrix",
        3,
        True,
        (),
    )
    assert saved.dismissed_at is not None

    await repository.remove(saved)
    assert await repository.get(finding.id, scope=MINE) is None


async def test_saving_a_finding_that_is_gone_changes_nothing(
    repository: CollectionFindingRepository,
) -> None:
    """A finding removed meanwhile is not brought back by a late save."""
    finding = _finding()
    await repository.save(finding)
    assert await repository.get(finding.id, scope=MINE) is None


async def test_another_persons_findings_are_never_seen(
    repository: CollectionFindingRepository,
) -> None:
    """Reading by id, by key and in a list is limited to the person's own."""
    theirs = _finding(YOU)
    await repository.add(theirs)
    await repository.add(_finding(ME, hub="c2"))

    assert await repository.get(theirs.id, scope=MINE) is None
    assert (
        await repository.get_by_key("tmdb", "collection", "c1", "movie", scope=MINE)
        is None
    )
    mine = await repository.list_all(dismissed=False, scope=MINE)
    assert [f.hub_id for f in mine] == ["c2"]
    assert [
        f.owner_id for f in await repository.list_all(dismissed=False, scope=YOURS)
    ] == [YOU]


async def test_the_list_splits_dismissed_from_the_rest_and_puts_big_gaps_first(
    repository: CollectionFindingRepository,
) -> None:
    """Most missing first, each in its own list."""
    small = _finding(hub="small", have=3, total=4)
    big = _finding(hub="big", have=2, total=9)
    away = _finding(hub="away", have=2, total=6)
    away.dismiss(away.updated_at)
    for finding in (small, big, away):
        await repository.add(finding)

    shown = await repository.list_all(dismissed=False, scope=MINE)
    aside = await repository.list_all(dismissed=True, scope=MINE)

    assert [f.hub_id for f in shown] == ["big", "small"]
    assert [f.hub_id for f in aside] == ["away"]
