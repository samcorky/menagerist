import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.graph.adapters.persistence.node_repository import (
    SqlAlchemyNodeRepository,
)
from app.modules.graph.domain.node import Node
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest, SortOrder

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration


def _fields(node: Node) -> tuple[object, ...]:
    return (
        node.id,
        node.owner_id,
        node.name,
        node.type,
        node.description,
        node.attributes,
        node.favourite,
        node.tags,
        node.extra_schema,
        node.created_at,
        node.updated_at,
        node.deleted_at,
    )


async def test_add_and_get_round_trips(db_session: AsyncSession) -> None:
    """A node added to the repository can be retrieved by id."""
    repository = SqlAlchemyNodeRepository(db_session)
    node = Node.create(owner_id=uuid.UUID(int=1), name="Alien", type="film")

    await repository.add(node)
    result = await repository.get(node.id, scope=ContentFilter.everyone())

    assert result is not None
    assert _fields(result) == _fields(node)


async def test_add_and_get_round_trips_a_null_extra_schema(
    db_session: AsyncSession,
) -> None:
    """A node with no overlay stores and returns `extra_schema` as None."""
    repository = SqlAlchemyNodeRepository(db_session)
    node = Node.create(owner_id=uuid.UUID(int=1), name="Alien", type="film")

    await repository.add(node)
    result = await repository.get(node.id, scope=ContentFilter.everyone())

    assert result is not None
    assert result.extra_schema is None


async def test_add_and_get_round_trips_an_extra_schema(
    db_session: AsyncSession,
) -> None:
    """A node's per-item overlay schema survives a round trip through JSONB."""
    repository = SqlAlchemyNodeRepository(db_session)
    schema = {
        "type": "object",
        "properties": {"signed": {"type": "boolean", "x-menagerist": {}}},
    }
    node = Node.create(
        owner_id=uuid.UUID(int=1), name="Alien", type="film", extra_schema=schema
    )

    await repository.add(node)
    result = await repository.get(node.id, scope=ContentFilter.everyone())

    assert result is not None
    assert result.extra_schema == schema


async def test_save_persists_a_changed_extra_schema(db_session: AsyncSession) -> None:
    """Updating extra_schema on an existing node and saving it persists the change."""
    repository = SqlAlchemyNodeRepository(db_session)
    node = Node.create(owner_id=uuid.UUID(int=1), name="Alien", type="film")
    await repository.add(node)

    node.update(extra_schema={"type": "object", "properties": {}})
    await repository.save(node)
    result = await repository.get(node.id, scope=ContentFilter.everyone())

    assert result is not None
    assert result.extra_schema == {"type": "object", "properties": {}}


async def test_get_returns_none_for_missing_node(db_session: AsyncSession) -> None:
    """get() returns None for an id that was never added."""
    repository = SqlAlchemyNodeRepository(db_session)

    assert await repository.get(uuid.uuid4(), scope=ContentFilter.everyone()) is None


async def test_list_orders_by_id_ascending(db_session: AsyncSession) -> None:
    """list() returns node ordered by id ascending, regardless of insert order."""
    repository = SqlAlchemyNodeRepository(db_session)
    nodes = [
        Node.create(owner_id=uuid.UUID(int=1), name="Alien", type="film")
        for _ in range(3)
    ]
    for node in reversed(nodes):
        await repository.add(node)

    result = await repository.list(scope=ContentFilter.everyone(), after=None, limit=10)

    assert [n.id for n in result] == sorted(n.id for n in nodes)


async def test_list_respects_after_and_limit(db_session: AsyncSession) -> None:
    """list() paginates using after/limit."""
    repository = SqlAlchemyNodeRepository(db_session)
    nodes = sorted(
        (
            Node.create(owner_id=uuid.UUID(int=1), name="Alien", type="film")
            for _ in range(4)
        ),
        key=lambda n: n.id,
    )
    for node in nodes:
        await repository.add(node)

    page = await repository.list(
        scope=ContentFilter.everyone(), after=nodes[0].id, limit=2
    )

    assert [n.id for n in page] == [n.id for n in nodes[1:3]]


async def test_save_persists_changes_to_an_existing_node(
    db_session: AsyncSession,
) -> None:
    """save() overwrites the stored node with the given instance."""
    repository = SqlAlchemyNodeRepository(db_session)
    node = Node.create(owner_id=uuid.UUID(int=1), name="Alien", type="film")
    await repository.add(node)

    node.update(name="Alien (1979)")
    await repository.save(node)

    result = await repository.get(node.id, scope=ContentFilter.everyone())
    assert result is not None
    assert result.name == "Alien (1979)"


async def test_get_returns_none_for_a_soft_deleted_node(
    db_session: AsyncSession,
) -> None:
    """get() treats a soft-deleted node as if it doesn't exist."""
    repository = SqlAlchemyNodeRepository(db_session)
    node = Node.create(owner_id=uuid.UUID(int=1), name="Alien", type="film")
    await repository.add(node)

    node.soft_delete()
    await repository.save(node)

    assert await repository.get(node.id, scope=ContentFilter.everyone()) is None


async def test_favourite_field_round_trips(db_session: AsyncSession) -> None:
    """A node created with favourite=True stores and retrieves the value correctly."""
    repository = SqlAlchemyNodeRepository(db_session)
    node = Node.create(owner_id=uuid.UUID(int=1), name="Alien", favourite=True)

    await repository.add(node)
    result = await repository.get(node.id, scope=ContentFilter.of(uuid.UUID(int=1)))

    assert result is not None
    assert result.favourite is True
    assert _fields(result) == _fields(node)


async def test_set_favourite_persists_and_leaves_the_node_alone(
    db_session: AsyncSession,
) -> None:
    """set_favourite() stores the caller's favourite without editing the node."""
    repository = SqlAlchemyNodeRepository(db_session)
    node = Node.create(owner_id=uuid.UUID(int=1), name="Alien")
    await repository.add(node)

    await repository.set_favourite(
        node.id, True, scope=ContentFilter.of(uuid.UUID(int=1))
    )

    result = await repository.get(node.id, scope=ContentFilter.of(uuid.UUID(int=1)))
    assert result is not None
    assert result.favourite is True
    assert result.updated_at == node.updated_at


async def test_list_filters_by_favourite(db_session: AsyncSession) -> None:
    """list(favourite=True) returns only favourited nodes."""
    repository = SqlAlchemyNodeRepository(db_session)
    starred = Node.create(owner_id=uuid.UUID(int=1), name="Alien", favourite=True)
    plain = Node.create(owner_id=uuid.UUID(int=1), name="Predator")
    await repository.add(starred)
    await repository.add(plain)

    result = await repository.list(
        scope=ContentFilter.of(uuid.UUID(int=1)), after=None, limit=10, favourite=True
    )

    assert [n.id for n in result] == [starred.id]


async def test_count_filters_by_favourite(db_session: AsyncSession) -> None:
    """count(favourite=True) counts only favourited nodes."""
    repository = SqlAlchemyNodeRepository(db_session)
    for _ in range(3):
        await repository.add(
            Node.create(owner_id=uuid.UUID(int=1), name="Alien", favourite=True)
        )
    for _ in range(2):
        await repository.add(Node.create(owner_id=uuid.UUID(int=1), name="Predator"))

    assert (
        await repository.count(scope=ContentFilter.of(uuid.UUID(int=1)), favourite=True)
        == 3
    )
    assert (
        await repository.count(
            scope=ContentFilter.of(uuid.UUID(int=1)), favourite=False
        )
        == 2
    )


async def test_list_excludes_soft_deleted_nodes(db_session: AsyncSession) -> None:
    """list() omits soft-deleted node."""
    repository = SqlAlchemyNodeRepository(db_session)
    kept = Node.create(owner_id=uuid.UUID(int=1), name="Alien", type="film")
    deleted = Node.create(owner_id=uuid.UUID(int=1), name="Predator", type="film")
    await repository.add(kept)
    await repository.add(deleted)

    deleted.soft_delete()
    await repository.save(deleted)

    result = await repository.list(scope=ContentFilter.everyone(), after=None, limit=10)

    assert [n.id for n in result] == [kept.id]


async def test_tags_round_trip(db_session: AsyncSession) -> None:
    """Tags are stored as JSONB and come back as the same list, and updates persist."""
    repository = SqlAlchemyNodeRepository(db_session)
    node = Node.create(
        owner_id=uuid.UUID(int=1), name="Alien", tags=["Sci-Fi", "horror"]
    )
    await repository.add(node)

    result = await repository.get(node.id, scope=ContentFilter.everyone())

    assert result is not None
    assert result.tags == ["sci-fi", "horror"]

    node.update(tags=["classic"])
    await repository.save(node)
    updated = await repository.get(node.id, scope=ContentFilter.everyone())

    assert updated is not None
    assert updated.tags == ["classic"]


async def test_count_and_list_with_attribute_use_jsonb_key_lookup(
    db_session: AsyncSession,
) -> None:
    """Only live nodes of the type whose JSONB attributes hold the key match."""
    repository = SqlAlchemyNodeRepository(db_session)
    nodes = [
        Node.create(
            owner_id=uuid.UUID(int=1),
            name=f"n{i}",
            type="film",
            attributes={"k": i, "keep": 1},
        )
        for i in range(3)
    ]
    gone = Node.create(
        owner_id=uuid.UUID(int=1), name="gone", type="film", attributes={"k": 9}
    )
    gone.soft_delete()
    for node in [
        *nodes,
        Node.create(
            owner_id=uuid.UUID(int=1), name="book", type="book", attributes={"k": 1}
        ),
        Node.create(
            owner_id=uuid.UUID(int=1), name="bare", type="film", attributes={"keep": 1}
        ),
        Node.create(
            owner_id=uuid.UUID(int=1), name="null", type="film", attributes={"k": None}
        ),
        gone,
    ]:
        await repository.add(node)

    assert (
        await repository.count_with_attribute(
            "film", "k", scope=ContentFilter.everyone()
        )
        == 4
    )
    page = await repository.list_with_attribute(
        "film", "k", after=None, limit=2, scope=ContentFilter.everyone()
    )
    assert len(page) == 2
    rest = await repository.list_with_attribute(
        "film", "k", after=page[-1].id, limit=10, scope=ContentFilter.everyone()
    )
    assert len(rest) == 2
    assert {n.name for n in [*page, *rest]} == {"n0", "n1", "n2", "null"}
    assert (
        await repository.count_with_attribute(
            "film", "missing", scope=ContentFilter.everyone()
        )
        == 0
    )


async def test_count_with_attribute_matches_an_exact_string_value(
    db_session: AsyncSession,
) -> None:
    """With `value`, JSONB containment counts only exact matches on that key."""
    repository = SqlAlchemyNodeRepository(db_session)
    cases: list[tuple[str, dict[str, object]]] = [
        ("a", {"s": "Draft"}),
        ("b", {"s": "Draft", "x": 1}),
        ("c", {"s": "Live"}),
        ("d", {"s": 1}),
        ("e", {"x": "Draft"}),
    ]
    for name, attrs in cases:
        await repository.add(
            Node.create(
                owner_id=uuid.UUID(int=1), name=name, type="film", attributes=attrs
            )
        )

    assert (
        await repository.count_with_attribute(
            "film", "s", value="Draft", scope=ContentFilter.everyone()
        )
        == 2
    )
    assert (
        await repository.count_with_attribute(
            "film", "s", value="1", scope=ContentFilter.everyone()
        )
        == 0
    )
    assert (
        await repository.count_with_attribute(
            "film", "s", scope=ContentFilter.everyone()
        )
        == 4
    )


async def test_count_with_attribute_value_matches_array_membership(
    db_session: AsyncSession,
) -> None:
    """With `value`, an array holding it counts; a partial match does not."""
    repository = SqlAlchemyNodeRepository(db_session)
    for name, held in [("a", ["CD", "Tape"]), ("b", ["Vinyl"]), ("c", "CD")]:
        await repository.add(
            Node.create(
                owner_id=uuid.UUID(int=1),
                name=name,
                type="film",
                attributes={"f": held},
            )
        )

    assert (
        await repository.count_with_attribute(
            "film", "f", value="CD", scope=ContentFilter.everyone()
        )
        == 2
    )
    assert (
        await repository.count_with_attribute(
            "film", "f", value="C", scope=ContentFilter.everyone()
        )
        == 0
    )


async def test_count_and_list_with_attribute_can_match_a_group_sub_key(
    db_session: AsyncSession,
) -> None:
    """With `sub_key`, `key` names a group array and its rows are matched instead."""
    repository = SqlAlchemyNodeRepository(db_session)
    has_ingredient = Node.create(
        owner_id=uuid.UUID(int=1),
        name="a",
        type="recipe",
        attributes={"ingredients": [{"name": "Flour", "unit": "g"}]},
    )
    other_row_shape = Node.create(
        owner_id=uuid.UUID(int=1),
        name="b",
        type="recipe",
        attributes={"ingredients": [{"name": "Salt"}]},
    )
    for node in [
        has_ingredient,
        other_row_shape,
        Node.create(
            owner_id=uuid.UUID(int=1),
            name="c",
            type="recipe",
            attributes={"ingredients": []},
        ),
        Node.create(owner_id=uuid.UUID(int=1), name="d", type="recipe", attributes={}),
    ]:
        await repository.add(node)

    assert (
        await repository.count_with_attribute(
            "recipe", "ingredients", sub_key="unit", scope=ContentFilter.everyone()
        )
        == 1
    )
    page = await repository.list_with_attribute(
        "recipe",
        "ingredients",
        sub_key="unit",
        after=None,
        limit=10,
        scope=ContentFilter.everyone(),
    )
    assert [n.id for n in page] == [has_ingredient.id]
    assert (
        await repository.count_with_attribute(
            "recipe",
            "ingredients",
            sub_key="unit",
            value="g",
            scope=ContentFilter.everyone(),
        )
        == 1
    )
    assert (
        await repository.count_with_attribute(
            "recipe",
            "ingredients",
            sub_key="unit",
            value="kg",
            scope=ContentFilter.everyone(),
        )
        == 0
    )


async def test_list_attribute_values_counts_distinct_strings_most_used_first(
    db_session: AsyncSession,
) -> None:
    """Only string-typed JSONB values count; ordered by count desc then value asc."""
    repository = SqlAlchemyNodeRepository(db_session)
    deleted = Node.create(
        owner_id=uuid.UUID(int=1), name="y", type="film", attributes={"status": "Draft"}
    )
    deleted.soft_delete()
    for node in [
        Node.create(
            owner_id=uuid.UUID(int=1),
            name="a",
            type="film",
            attributes={"status": "Draft"},
        ),
        Node.create(
            owner_id=uuid.UUID(int=1),
            name="b",
            type="film",
            attributes={"status": "Draft"},
        ),
        Node.create(
            owner_id=uuid.UUID(int=1),
            name="c",
            type="film",
            attributes={"status": "Live"},
        ),
        Node.create(
            owner_id=uuid.UUID(int=1), name="d", type="film", attributes={"status": 1}
        ),
        Node.create(
            owner_id=uuid.UUID(int=1),
            name="e",
            type="film",
            attributes={"status": True},
        ),
        Node.create(
            owner_id=uuid.UUID(int=1),
            name="f",
            type="film",
            attributes={"status": None},
        ),
        Node.create(owner_id=uuid.UUID(int=1), name="g", type="film", attributes={}),
        Node.create(
            owner_id=uuid.UUID(int=1),
            name="h",
            type="book",
            attributes={"status": "Draft"},
        ),
        deleted,
    ]:
        await repository.add(node)

    values = await repository.list_attribute_values(
        "film", "status", scope=ContentFilter.everyone()
    )

    assert values == [("Draft", 2), ("Live", 1)]


async def test_list_attribute_values_filters_by_q_and_limit(
    db_session: AsyncSession,
) -> None:
    """`q` filters case-insensitively by substring; `limit` caps the results."""
    repository = SqlAlchemyNodeRepository(db_session)
    for name, status in [("a", "Draft"), ("b", "Draft"), ("c", "Live")]:
        await repository.add(
            Node.create(
                owner_id=uuid.UUID(int=1),
                name=name,
                type="film",
                attributes={"status": status},
            )
        )

    assert await repository.list_attribute_values(
        "film", "status", q="live", scope=ContentFilter.everyone()
    ) == [("Live", 1)]
    assert await repository.list_attribute_values(
        "film", "status", limit=1, scope=ContentFilter.everyone()
    ) == [("Draft", 2)]


_BACKSLASH = chr(92)
_EXCLUSIONS = {"film": ["old_note", "internal", "stars"]}


async def _search_ids(
    repository: SqlAlchemyNodeRepository,
    q: str,
    exclusions: dict[str, list[str]] | None = None,
) -> list[uuid.UUID]:
    listed = await repository.list(
        scope=ContentFilter.everyone(),
        after=None,
        limit=50,
        q=q,
        attribute_search_exclusions=exclusions,
    )
    counted = await repository.count(
        scope=ContentFilter.everyone(), q=q, attribute_search_exclusions=exclusions
    )
    assert counted == len(listed), q
    return [node.id for node in listed]


async def test_search_matches_attribute_values_but_not_keys(
    db_session: AsyncSession,
) -> None:
    """Strings, numbers and group cells match; key names, booleans and nulls do not."""
    repository = SqlAlchemyNodeRepository(db_session)
    film = Node.create(
        owner_id=uuid.UUID(int=1),
        name="Alien",
        type="film",
        attributes={
            "director": "Ridley Scott",
            "year": 1979,
            "seen": True,
            "nothing": None,
            "cast": [{"name": "Sigourney Weaver", "role": "Ripley"}],
        },
    )
    await repository.add(film)

    for q in ("scott", "1979", "ripley", "WEAVER"):
        assert await _search_ids(repository, q) == [film.id], q
    for q in ("director", "true", "seen", "nothing", "role", "null"):
        assert await _search_ids(repository, q) == [], q


async def test_search_exclusions_apply_only_to_their_type(
    db_session: AsyncSession,
) -> None:
    """Excluded keys are skipped for that type; the same key elsewhere still matches."""
    repository = SqlAlchemyNodeRepository(db_session)
    film = Node.create(
        owner_id=uuid.UUID(int=1),
        name="Alien",
        type="film",
        attributes={"old_note": "gooey", "internal": "secret", "stars": 5},
    )
    person = Node.create(
        owner_id=uuid.UUID(int=1),
        name="Ripley",
        type="person",
        attributes={"old_note": "gooey"},
    )
    untyped = Node.create(
        owner_id=uuid.UUID(int=1), name="Loose", attributes={"internal": "secret"}
    )
    for node in (film, person, untyped):
        await repository.add(node)

    assert await _search_ids(repository, "gooey", _EXCLUSIONS) == [person.id]
    assert await _search_ids(repository, "secret", _EXCLUSIONS) == [untyped.id]
    assert await _search_ids(repository, "5", _EXCLUSIONS) == []
    assert sorted(await _search_ids(repository, "gooey")) == sorted(
        [film.id, person.id]
    )


async def test_search_still_matches_name_and_description(
    db_session: AsyncSession,
) -> None:
    """A type with exclusions can still be found by name and description."""
    repository = SqlAlchemyNodeRepository(db_session)
    film = Node.create(
        owner_id=uuid.UUID(int=1), name="Alien", type="film", description="a xenomorph"
    )
    await repository.add(film)

    assert await _search_ids(repository, "alien", _EXCLUSIONS) == [film.id]
    assert await _search_ids(repository, "xeno", _EXCLUSIONS) == [film.id]


async def test_search_treats_like_wildcards_and_backslash_literally(
    db_session: AsyncSession,
) -> None:
    """`%`, `_` and the escape character in the query match only themselves."""
    repository = SqlAlchemyNodeRepository(db_session)
    pct = Node.create(owner_id=uuid.UUID(int=1), name="100% sure")
    under = Node.create(owner_id=uuid.UUID(int=1), name="a_b")
    slash = Node.create(
        owner_id=uuid.UUID(int=1),
        name="x",
        attributes={"path": "c:" + _BACKSLASH + "temp"},
    )
    plain = Node.create(owner_id=uuid.UUID(int=1), name="Plain")
    for node in (pct, under, slash, plain):
        await repository.add(node)

    assert await _search_ids(repository, "%") == [pct.id]
    assert await _search_ids(repository, "_") == [under.id]
    assert await _search_ids(repository, _BACKSLASH) == [slash.id]
    assert await _search_ids(repository, _BACKSLASH + "temp") == [slash.id]


async def test_search_ignores_deleted_nodes(db_session: AsyncSession) -> None:
    """Soft-deleted nodes never match."""
    repository = SqlAlchemyNodeRepository(db_session)
    node = Node.create(
        owner_id=uuid.UUID(int=1), name="Gone", attributes={"note": "findme"}
    )
    node.deleted_at = node.created_at
    await repository.add(node)

    assert await _search_ids(repository, "findme") == []


async def _seed_for_ids(
    db_session: AsyncSession,
) -> tuple[SqlAlchemyNodeRepository, list[Node]]:
    """Add four nodes (film, film, film favourite, book) and return them by id order."""
    repository = SqlAlchemyNodeRepository(db_session)
    nodes = [
        Node.create(owner_id=uuid.UUID(int=1), name="Alien", type="film"),
        Node.create(owner_id=uuid.UUID(int=1), name="Aliens", type="film"),
        Node.create(
            owner_id=uuid.UUID(int=1), name="Blade Runner", type="film", favourite=True
        ),
        Node.create(owner_id=uuid.UUID(int=1), name="Dune", type="book"),
    ]
    for node in nodes:
        await repository.add(node)
    return repository, nodes


async def test_ids_restricts_list_and_count(db_session: AsyncSession) -> None:
    """`ids` limits list() and count() to those nodes, in id order."""
    repository, nodes = await _seed_for_ids(db_session)
    wanted = {nodes[3].id, nodes[1].id}

    result = await repository.list(
        scope=ContentFilter.everyone(), after=None, limit=10, ids=wanted
    )

    assert [n.id for n in result] == [nodes[1].id, nodes[3].id]
    assert await repository.count(scope=ContentFilter.everyone(), ids=wanted) == 2


async def test_ids_none_means_no_restriction(db_session: AsyncSession) -> None:
    """`ids=None` applies no id restriction."""
    repository, nodes = await _seed_for_ids(db_session)

    assert len(
        await repository.list(
            scope=ContentFilter.everyone(), after=None, limit=10, ids=None
        )
    ) == len(nodes)
    assert await repository.count(scope=ContentFilter.everyone(), ids=None) == len(
        nodes
    )


async def test_empty_ids_returns_nothing(db_session: AsyncSession) -> None:
    """An empty `ids` collection yields no results and a zero count."""
    repository, _ = await _seed_for_ids(db_session)

    assert (
        await repository.list(
            scope=ContentFilter.everyone(), after=None, limit=10, ids=set()
        )
        == []
    )
    assert await repository.count(scope=ContentFilter.everyone(), ids=set()) == 0


async def test_ids_ignores_unknown_and_deleted_nodes(db_session: AsyncSession) -> None:
    """Ids of missing or soft-deleted nodes never appear."""
    repository, nodes = await _seed_for_ids(db_session)
    nodes[0].soft_delete()
    await repository.save(nodes[0])
    wanted = [nodes[0].id, nodes[1].id, uuid.uuid4()]

    result = await repository.list(
        scope=ContentFilter.everyone(), after=None, limit=10, ids=wanted
    )

    assert [n.id for n in result] == [nodes[1].id]
    assert await repository.count(scope=ContentFilter.everyone(), ids=wanted) == 1


async def test_ids_combines_with_other_filters(db_session: AsyncSession) -> None:
    """`ids` is ANDed with type, q, favourite, after and limit."""
    repository, nodes = await _seed_for_ids(db_session)
    everything = {n.id for n in nodes}
    films = {nodes[0].id, nodes[1].id, nodes[3].id}

    by_type = await repository.list(
        scope=ContentFilter.everyone(), after=None, limit=10, ids=films, type="film"
    )
    assert [n.id for n in by_type] == [nodes[0].id, nodes[1].id]
    assert (
        await repository.count(scope=ContentFilter.everyone(), ids=films, type="film")
        == 2
    )

    by_q = await repository.list(
        scope=ContentFilter.everyone(), after=None, limit=10, ids=films, q="alien"
    )
    assert [n.id for n in by_q] == [nodes[0].id, nodes[1].id]
    assert (
        await repository.count(scope=ContentFilter.everyone(), ids=films, q="alien")
        == 2
    )

    by_fav = await repository.list(
        scope=ContentFilter.of(uuid.UUID(int=1)),
        after=None,
        limit=10,
        ids=films,
        favourite=True,
    )
    assert by_fav == []
    assert (
        await repository.count(
            scope=ContentFilter.of(uuid.UUID(int=1)), ids=everything, favourite=True
        )
        == 1
    )

    paged = await repository.list(
        scope=ContentFilter.everyone(), after=nodes[0].id, limit=1, ids=films
    )
    assert [n.id for n in paged] == [nodes[1].id]
    nxt = await repository.list(
        scope=ContentFilter.everyone(), after=nodes[1].id, limit=5, ids=films
    )
    assert [n.id for n in nxt] == [nodes[3].id]


async def test_search_ignores_accents_both_ways(db_session: AsyncSession) -> None:
    """Accented text matches plain `q` and vice versa, in name, description, values."""
    repository = SqlAlchemyNodeRepository(db_session)
    by_name = Node.create(owner_id=uuid.UUID(int=1), name="Café", type="film")
    by_description = Node.create(
        owner_id=uuid.UUID(int=1), name="X", description="Crème brûlée"
    )
    by_value = Node.create(
        owner_id=uuid.UUID(int=1), name="Y", type="film", attributes={"director": "Zoë"}
    )
    plain = Node.create(owner_id=uuid.UUID(int=1), name="Cafe plain")
    percent = Node.create(owner_id=uuid.UUID(int=1), name="50% café")
    for node in (by_name, by_description, by_value, plain, percent):
        await repository.add(node)

    async def ids(q: str) -> set[uuid.UUID]:
        return set(await _search_ids(repository, q))

    assert await ids("cafe") == {by_name.id, plain.id, percent.id}
    assert await ids("CAFÉ") == {by_name.id, plain.id, percent.id}
    assert await ids("creme brulee") == {by_description.id}
    assert await ids("zoe") == {by_value.id}
    assert await ids("zoë") == {by_value.id}
    # The % is read literally, so it is "50% café" that holds the text; the other two
    # cafés are only close to it, which a search of this length also finds.
    assert await ids("50% cafe") == {percent.id, plain.id, by_name.id}
    assert await ids("50% café") == {percent.id, plain.id, by_name.id}


async def test_list_attribute_values_q_ignores_accents(
    db_session: AsyncSession,
) -> None:
    """Attribute value suggestions fold accents in both directions."""
    repository = SqlAlchemyNodeRepository(db_session)
    await repository.add(
        Node.create(
            owner_id=uuid.UUID(int=1), name="a", type="film", attributes={"s": "Zoë"}
        )
    )
    await repository.add(
        Node.create(
            owner_id=uuid.UUID(int=1), name="b", type="film", attributes={"s": "Zoe"}
        )
    )

    expected = [("Zoe", 1), ("Zoë", 1)]
    assert (
        await repository.list_attribute_values(
            "film", "s", q="zoe", scope=ContentFilter.everyone()
        )
        == expected
    )
    assert (
        await repository.list_attribute_values(
            "film", "s", q="ZOË", scope=ContentFilter.everyone()
        )
        == expected
    )


async def test_count_with_limit_stops_at_the_limit(db_session: AsyncSession) -> None:
    """`limit` caps the count; without it the count is exact."""
    repository = SqlAlchemyNodeRepository(db_session)
    for i in range(5):
        await repository.add(
            Node.create(owner_id=uuid.UUID(int=1), name=f"Coin {i}", type="coin")
        )
    scope = ContentFilter.everyone()

    assert await repository.count(scope=scope, q="coin") == 5
    assert await repository.count(scope=scope, q="coin", limit=3) == 3
    assert await repository.count(scope=scope, q="coin", limit=9) == 5
    assert await repository.count(scope=scope, type="coin", limit=2) == 2


async def _add_all(
    repository: SqlAlchemyNodeRepository, rows: list[tuple[str, str | None]]
) -> list[Node]:
    owner = uuid.UUID(int=1)
    nodes = [Node.create(owner_id=owner, name=n, type=t) for n, t in rows]
    for node in nodes:
        await repository.add(node)
    return nodes


async def test_page_sorts_by_name_ignoring_case_and_accents(
    db_session: AsyncSession,
) -> None:
    """`name` orders by the folded name, as the search sort does; ties by id."""
    repository = SqlAlchemyNodeRepository(db_session)
    await _add_all(
        repository,
        [
            ("banana", "a"),
            ("Apple", "a"),
            ("Éclair", "a"),
            ("apple", "a"),
            ("date", "a"),
        ],
    )

    found = await repository.page(
        scope=ContentFilter.everyone(), page=PageRequest(sort="name")
    )

    assert [n.name for n in found.items] == [
        "Apple",
        "apple",
        "banana",
        "date",
        "Éclair",
    ]


@pytest.mark.parametrize("order", list(SortOrder))
@pytest.mark.parametrize("sort", [None, "name", "type", "created_at", "updated_at"])
async def test_page_cursors_visit_every_node_once_in_order(
    db_session: AsyncSession, sort: str | None, order: SortOrder
) -> None:
    """Following `next` never repeats an item or skips one, even with empty types."""
    repository = SqlAlchemyNodeRepository(db_session)
    await _add_all(
        repository,
        [("b", "x"), ("a", None), ("c", "y"), ("d", "x"), ("e", None), ("f", "y")],
    )
    scope = ContentFilter.everyone()
    everything = (
        await repository.page(
            scope=scope, page=PageRequest(sort=sort, order=order, limit=100)
        )
    ).items

    seen: list[uuid.UUID] = []
    request = PageRequest(sort=sort, order=order, limit=2)
    while True:
        found = await repository.page(scope=scope, page=request)
        seen.extend(n.id for n in found.items)
        if found.next is None:
            break
        request = PageRequest(after=found.next, sort=sort, order=order, limit=2)

    assert seen == [n.id for n in everything]
    assert len(set(seen)) == 6


async def test_page_applies_the_filters_and_stays_in_scope(
    db_session: AsyncSession,
) -> None:
    """`type`, `q` and `ids` narrow the page, and another owner's items never appear."""
    repository = SqlAlchemyNodeRepository(db_session)
    mine = await _add_all(
        repository, [("Alien", "film"), ("Aliens", "film"), ("Dune", "book")]
    )
    theirs = Node.create(owner_id=uuid.UUID(int=2), name="Alien 3", type="film")
    await repository.add(theirs)
    scope = ContentFilter.of(uuid.UUID(int=1))

    films = await repository.page(
        scope=scope, page=PageRequest(sort="name"), type="film"
    )
    searched = await repository.page(scope=scope, page=PageRequest(), q="alien")
    chosen = await repository.page(
        scope=scope, page=PageRequest(), ids={mine[2].id, theirs.id}
    )
    none = await repository.page(scope=scope, page=PageRequest(), ids=set())

    assert [n.name for n in films.items] == ["Alien", "Aliens"]
    assert {n.name for n in searched.items} == {"Alien", "Aliens"}
    assert [n.name for n in chosen.items] == ["Dune"]
    assert none.items == []
