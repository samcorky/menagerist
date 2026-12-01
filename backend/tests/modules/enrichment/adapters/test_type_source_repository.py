"""One contract for every type source repository: in memory and Postgres."""

import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.enrichment.adapters.persistence import (
    in_memory_type_source_repository as in_memory,
)
from app.modules.enrichment.adapters.persistence.type_source_repository import (
    SqlAlchemyTypeSourceRepository,
)
from app.modules.enrichment.domain.type_source import TypeSource
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ValidationError

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.enrichment.ports.type_source_repository import TypeSourceRepository

ME, YOU = uuid.uuid4(), uuid.uuid4()
FILM, ACTOR = uuid.uuid4(), uuid.uuid4()


@pytest.fixture(
    params=["in_memory", pytest.param("postgres", marks=pytest.mark.integration)]
)
def repository(request: pytest.FixtureRequest) -> TypeSourceRepository:
    """Each implementation, empty."""
    if request.param == "in_memory":
        return in_memory.InMemoryTypeSourceRepository()
    session: AsyncSession = request.getfixturevalue("db_session")
    return SqlAlchemyTypeSourceRepository(session)


def _source(
    owner: uuid.UUID = ME,
    type_id: uuid.UUID = FILM,
    provider: str = "tmdb",
    kind: str = "movie",
    position: int = 0,
) -> TypeSource:
    return TypeSource.create(
        owner, type_id, provider, kind, {"title": "name"}, position=position
    )


async def test_sources_in_the_same_place_are_read_back_by_provider(
    repository: TypeSourceRepository,
) -> None:
    """Sources with no order of their own come back ordered by provider."""
    await repository.replace_for_type(
        FILM, [_source(provider="tmdb"), _source(provider="imdb")], owner_id=ME
    )

    found = await repository.list_for_type(FILM, scope=ContentFilter.of(ME))

    assert [s.provider for s in found] == ["imdb", "tmdb"]
    assert found[1].kind == "movie"
    assert found[1].mapping == {"title": "name"}


async def test_a_types_sources_come_back_in_the_order_they_were_given(
    repository: TypeSourceRepository,
) -> None:
    """The place in the list wins over the provider's name, for one type or several."""
    scope = ContentFilter.of(ME)
    await repository.replace_for_type(
        FILM,
        [_source(provider="tmdb", position=0), _source(provider="imdb", position=1)],
        owner_id=ME,
    )
    await repository.replace_for_type(
        ACTOR,
        [
            _source(type_id=ACTOR, provider="b", position=1),
            _source(type_id=ACTOR, provider="a", position=0),
        ],
        owner_id=ME,
    )

    one = await repository.list_for_type(FILM, scope=scope)
    many = await repository.list_for_types([FILM, ACTOR], scope=scope)

    assert [(s.provider, s.position) for s in one] == [("tmdb", 0), ("imdb", 1)]
    assert [s.provider for s in many[FILM]] == ["tmdb", "imdb"]
    assert [s.provider for s in many[ACTOR]] == ["a", "b"]


async def test_replacing_swaps_the_whole_list(
    repository: TypeSourceRepository,
) -> None:
    """A source left out of the new list is gone; one kept is updated."""
    scope = ContentFilter.of(ME)
    await repository.replace_for_type(
        FILM, [_source(provider="tmdb"), _source(provider="imdb")], owner_id=ME
    )

    await repository.replace_for_type(
        FILM, [_source(provider="tmdb", kind="tv")], owner_id=ME
    )

    found = await repository.list_for_type(FILM, scope=scope)
    assert [(s.provider, s.kind) for s in found] == [("tmdb", "tv")]


async def test_replacing_with_nothing_clears_the_type(
    repository: TypeSourceRepository,
) -> None:
    """An empty list removes every source."""
    await repository.replace_for_type(FILM, [_source()], owner_id=ME)

    await repository.replace_for_type(FILM, [], owner_id=ME)

    assert await repository.list_for_type(FILM, scope=ContentFilter.of(ME)) == []


async def test_a_type_has_one_source_per_provider(
    repository: TypeSourceRepository,
) -> None:
    """Two kinds from one provider on one type is a mistake, caught before storage."""
    with pytest.raises(ValidationError):
        await repository.replace_for_type(
            FILM, [_source(kind="movie"), _source(kind="tv")], owner_id=ME
        )


async def test_several_types_are_listed_together(
    repository: TypeSourceRepository,
) -> None:
    """One call answers for every type asked about, empty ones included."""
    await repository.replace_for_type(FILM, [_source()], owner_id=ME)
    await repository.replace_for_type(
        ACTOR, [_source(type_id=ACTOR, kind="person")], owner_id=ME
    )

    found = await repository.list_for_types(
        [FILM, ACTOR, uuid.uuid4()], scope=ContentFilter.of(ME)
    )

    assert {type_id: [s.kind for s in rows] for type_id, rows in found.items()} == {
        FILM: ["movie"],
        ACTOR: ["person"],
    }


async def test_removing_a_types_sources_leaves_other_types_alone(
    repository: TypeSourceRepository,
) -> None:
    """A deleted type takes only its own sources."""
    scope = ContentFilter.of(ME)
    await repository.replace_for_type(FILM, [_source()], owner_id=ME)
    await repository.replace_for_type(ACTOR, [_source(type_id=ACTOR)], owner_id=ME)

    await repository.remove_for_type(FILM, scope=scope)

    assert await repository.list_for_type(FILM, scope=scope) == []
    assert len(await repository.list_for_type(ACTOR, scope=scope)) == 1


async def test_one_persons_sources_are_invisible_to_another(
    repository: TypeSourceRepository,
) -> None:
    """Every read is scoped to the owner."""
    await repository.replace_for_type(FILM, [_source()], owner_id=ME)
    yours = ContentFilter.of(YOU)

    assert await repository.list_for_type(FILM, scope=yours) == []
    assert await repository.list_for_types([FILM], scope=yours) == {}


async def test_replacing_never_touches_another_persons_sources(
    repository: TypeSourceRepository,
) -> None:
    """Two people may each configure the same type id; replacing is per owner."""
    await repository.replace_for_type(FILM, [_source(owner=ME)], owner_id=ME)
    await repository.replace_for_type(
        FILM, [_source(owner=YOU, provider="imdb")], owner_id=YOU
    )

    mine = await repository.list_for_type(FILM, scope=ContentFilter.of(ME))

    assert [s.provider for s in mine] == ["tmdb"]
