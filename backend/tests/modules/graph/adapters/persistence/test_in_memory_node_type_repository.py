import uuid

from app.modules.graph.adapters.persistence.in_memory_node_type_repository import (
    InMemoryNodeTypeRepository,
)
from app.modules.graph.domain.node_type import NodeType
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import Cursor, PageRequest


async def test_add_and_get_round_trips() -> None:
    """A node type added to the repository can be retrieved by id."""
    repo = InMemoryNodeTypeRepository()
    nt = NodeType.create(owner_id=SYSTEM_ACTOR.id, slug="film", label="Film")

    await repo.add(nt)

    assert await repo.get(nt.id, scope=ContentFilter.everyone()) is nt


async def test_list_subtypes_returns_only_live_subtypes_in_scope() -> None:
    """The same answer as the database: live subtypes of that parent, by id."""
    repo = InMemoryNodeTypeRepository()
    owner = uuid.UUID(int=1)
    other_owner = uuid.UUID(int=2)
    poster = NodeType.create(owner_id=owner, slug="poster", label="P", parent="memo")
    figure = NodeType.create(owner_id=owner, slug="figure", label="F", parent="memo")
    gone = NodeType.create(owner_id=owner, slug="print", label="R", parent="memo")
    gone.soft_delete()
    theirs = NodeType.create(owner_id=other_owner, slug="mug", label="M", parent="memo")
    top = NodeType.create(owner_id=owner, slug="memo", label="Memo")
    for row in (poster, figure, gone, theirs, top):
        await repo.add(row)

    found = await repo.list_subtypes("memo", scope=ContentFilter.of(owner))
    first = await repo.page_subtypes(
        "memo", scope=ContentFilter.of(owner), page=PageRequest(limit=1)
    )
    rest = await repo.page_subtypes(
        "memo",
        scope=ContentFilter.of(owner),
        page=PageRequest(after=Cursor.after_id(poster.id)),
    )

    assert [str(t.slug) for t in found] == ["poster", "figure"]
    assert [str(t.slug) for t in first.items] == ["poster"]
    assert first.next is not None
    assert [str(t.slug) for t in rest.items] == ["figure"]
    assert rest.next is None


async def test_get_returns_none_for_missing_id() -> None:
    """get() returns None for an id that was never added."""
    repo = InMemoryNodeTypeRepository()

    assert await repo.get(uuid.uuid4(), scope=ContentFilter.everyone()) is None


async def test_get_by_slug_returns_matching_node_type() -> None:
    """get_by_slug() returns the node type with the matching slug."""
    repo = InMemoryNodeTypeRepository()
    nt = NodeType.create(owner_id=SYSTEM_ACTOR.id, slug="film", label="Film")
    await repo.add(nt)

    assert await repo.get_by_slug("film", scope=ContentFilter.everyone()) is nt


async def test_get_by_slug_returns_none_for_unknown_slug() -> None:
    """get_by_slug() returns None when the slug doesn't match anything."""
    repo = InMemoryNodeTypeRepository()

    assert await repo.get_by_slug("unknown", scope=ContentFilter.everyone()) is None


async def test_list_orders_by_id_ascending() -> None:
    """list() returns node types ordered by id ascending."""
    repo = InMemoryNodeTypeRepository()
    types = [
        NodeType.create(owner_id=SYSTEM_ACTOR.id, slug=f"type-{i}", label=f"Type {i}")
        for i in range(3)
    ]
    for nt in reversed(types):
        await repo.add(nt)

    result = (
        await repo.list(scope=ContentFilter.everyone(), page=PageRequest(limit=10))
    ).items

    assert result == sorted(types, key=lambda t: t.id)


async def test_list_respects_after_and_limit() -> None:
    """list() paginates using after/limit."""
    repo = InMemoryNodeTypeRepository()
    types = sorted(
        (
            NodeType.create(
                owner_id=SYSTEM_ACTOR.id, slug=f"type-{i}", label=f"Type {i}"
            )
            for i in range(4)
        ),
        key=lambda t: t.id,
    )
    for nt in types:
        await repo.add(nt)

    page = (
        await repo.list(
            scope=ContentFilter.everyone(),
            page=PageRequest(after=Cursor.after_id(types[0].id), limit=2),
        )
    ).items

    assert page == types[1:3]


async def test_save_persists_changes() -> None:
    """save() overwrites the stored node type."""
    repo = InMemoryNodeTypeRepository()
    nt = NodeType.create(owner_id=SYSTEM_ACTOR.id, slug="film", label="Film")
    await repo.add(nt)

    nt.label = "Movie"
    await repo.save(nt)

    result = await repo.get(nt.id, scope=ContentFilter.everyone())
    assert result is not None
    assert result.label == "Movie"


async def test_get_returns_none_for_soft_deleted() -> None:
    """get() treats a soft-deleted node type as if it doesn't exist."""
    repo = InMemoryNodeTypeRepository()
    nt = NodeType.create(owner_id=SYSTEM_ACTOR.id, slug="film", label="Film")
    await repo.add(nt)

    nt.soft_delete()
    await repo.save(nt)

    assert await repo.get(nt.id, scope=ContentFilter.everyone()) is None


async def test_list_excludes_soft_deleted() -> None:
    """list() omits soft-deleted node types."""
    repo = InMemoryNodeTypeRepository()
    kept = NodeType.create(owner_id=SYSTEM_ACTOR.id, slug="film", label="Film")
    deleted = NodeType.create(owner_id=SYSTEM_ACTOR.id, slug="book", label="Book")
    await repo.add(kept)
    await repo.add(deleted)

    deleted.soft_delete()
    await repo.save(deleted)

    result = (
        await repo.list(scope=ContentFilter.everyone(), page=PageRequest(limit=10))
    ).items

    assert result == [kept]


async def test_get_by_slug_returns_none_for_soft_deleted() -> None:
    """get_by_slug() does not return soft-deleted node types."""
    repo = InMemoryNodeTypeRepository()
    nt = NodeType.create(owner_id=SYSTEM_ACTOR.id, slug="film", label="Film")
    await repo.add(nt)
    nt.soft_delete()
    await repo.save(nt)

    assert await repo.get_by_slug("film", scope=ContentFilter.everyone()) is None


async def test_list_q_finds_a_label_despite_a_typo_but_not_the_description() -> None:
    """A close label matches; the slug and description must hold the text exactly."""
    repository = InMemoryNodeTypeRepository()
    owner = uuid.uuid7()
    close = NodeType.create(owner_id=owner, slug="film", label="Documentary")
    other = NodeType.create(
        owner_id=owner, slug="clip", label="Clip", description="A documentry short"
    )
    for node_type in (close, other):
        await repository.add(node_type)

    page = await repository.list(
        scope=ContentFilter.everyone(), page=PageRequest(limit=100), q="documentery"
    )
    missed = await repository.list(
        scope=ContentFilter.everyone(), page=PageRequest(limit=100), q="documentry"
    )

    assert {t.id for t in page.items} == {close.id}
    assert {t.id for t in missed.items} == {close.id, other.id}
