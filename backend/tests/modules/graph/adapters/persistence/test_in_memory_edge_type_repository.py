import uuid

from app.modules.graph.adapters.persistence.in_memory_edge_type_repository import (
    InMemoryEdgeTypeRepository,
)
from app.modules.graph.domain.edge_type import EdgeType
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import Cursor, PageRequest


async def test_add_and_get_round_trips() -> None:
    """An edge type added to the repository can be retrieved by id."""
    repo = InMemoryEdgeTypeRepository()
    et = EdgeType.create(
        owner_id=SYSTEM_ACTOR.id, slug="directed-by", label="Directed By"
    )

    await repo.add(et)

    assert await repo.get(et.id, scope=ContentFilter.everyone()) is et


async def test_get_returns_none_for_missing_id() -> None:
    """get() returns None for an id that was never added."""
    repo = InMemoryEdgeTypeRepository()

    assert await repo.get(uuid.uuid4(), scope=ContentFilter.everyone()) is None


async def test_get_by_slug_returns_matching_edge_type() -> None:
    """get_by_slug() returns the edge type with the matching slug."""
    repo = InMemoryEdgeTypeRepository()
    et = EdgeType.create(
        owner_id=SYSTEM_ACTOR.id, slug="directed-by", label="Directed By"
    )
    await repo.add(et)

    assert await repo.get_by_slug("directed-by", scope=ContentFilter.everyone()) is et


async def test_get_by_slug_returns_none_for_unknown_slug() -> None:
    """get_by_slug() returns None when the slug doesn't match anything."""
    repo = InMemoryEdgeTypeRepository()

    assert await repo.get_by_slug("unknown", scope=ContentFilter.everyone()) is None


async def test_list_orders_by_id_ascending() -> None:
    """list() returns edge types ordered by id ascending."""
    repo = InMemoryEdgeTypeRepository()
    types = [
        EdgeType.create(owner_id=SYSTEM_ACTOR.id, slug=f"type-{i}", label=f"Type {i}")
        for i in range(3)
    ]
    for et in reversed(types):
        await repo.add(et)

    result = (
        await repo.list(scope=ContentFilter.everyone(), page=PageRequest(limit=10))
    ).items

    assert result == sorted(types, key=lambda t: t.id)


async def test_list_respects_after_and_limit() -> None:
    """list() paginates using after/limit."""
    repo = InMemoryEdgeTypeRepository()
    types = sorted(
        (
            EdgeType.create(
                owner_id=SYSTEM_ACTOR.id, slug=f"type-{i}", label=f"Type {i}"
            )
            for i in range(4)
        ),
        key=lambda t: t.id,
    )
    for et in types:
        await repo.add(et)

    page = (
        await repo.list(
            scope=ContentFilter.everyone(),
            page=PageRequest(after=Cursor.after_id(types[0].id), limit=2),
        )
    ).items

    assert page == types[1:3]


async def test_save_persists_changes() -> None:
    """save() overwrites the stored edge type."""
    repo = InMemoryEdgeTypeRepository()
    et = EdgeType.create(
        owner_id=SYSTEM_ACTOR.id, slug="directed-by", label="Directed By"
    )
    await repo.add(et)

    et.label = "Helmed By"
    await repo.save(et)

    result = await repo.get(et.id, scope=ContentFilter.everyone())
    assert result is not None
    assert result.label == "Helmed By"


async def test_get_returns_none_for_soft_deleted() -> None:
    """get() treats a soft-deleted edge type as if it doesn't exist."""
    repo = InMemoryEdgeTypeRepository()
    et = EdgeType.create(
        owner_id=SYSTEM_ACTOR.id, slug="directed-by", label="Directed By"
    )
    await repo.add(et)

    et.soft_delete()
    await repo.save(et)

    assert await repo.get(et.id, scope=ContentFilter.everyone()) is None


async def test_list_excludes_soft_deleted() -> None:
    """list() omits soft-deleted edge types."""
    repo = InMemoryEdgeTypeRepository()
    kept = EdgeType.create(
        owner_id=SYSTEM_ACTOR.id, slug="directed-by", label="Directed By"
    )
    deleted = EdgeType.create(
        owner_id=SYSTEM_ACTOR.id, slug="written-by", label="Written By"
    )
    await repo.add(kept)
    await repo.add(deleted)

    deleted.soft_delete()
    await repo.save(deleted)

    result = (
        await repo.list(scope=ContentFilter.everyone(), page=PageRequest(limit=10))
    ).items

    assert result == [kept]


async def test_get_by_slug_returns_none_for_soft_deleted() -> None:
    """get_by_slug() does not return soft-deleted edge types."""
    repo = InMemoryEdgeTypeRepository()
    et = EdgeType.create(
        owner_id=SYSTEM_ACTOR.id, slug="directed-by", label="Directed By"
    )
    await repo.add(et)
    et.soft_delete()
    await repo.save(et)

    assert await repo.get_by_slug("directed-by", scope=ContentFilter.everyone()) is None


async def test_list_q_finds_a_label_despite_a_typo_but_not_the_slug() -> None:
    """A close label matches; the slug and description must hold the text exactly."""
    repository = InMemoryEdgeTypeRepository()
    owner = uuid.uuid7()
    directed = EdgeType.create(
        owner_id=owner, slug="made-by", label="Directed by", reverse_label="Directed"
    )
    other = EdgeType.create(owner_id=owner, slug="zebra-herd", label="Note")
    for edge_type in (directed, other):
        await repository.add(edge_type)

    async def ids(q: str) -> set[uuid.UUID]:
        page = await repository.list(
            scope=ContentFilter.everyone(), page=PageRequest(limit=100), q=q
        )
        return {t.id for t in page.items}

    assert await ids("directd") == {directed.id}
    assert await ids("zebra-hrd") == set()
