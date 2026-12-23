"""The enrichment module's view of an item, read through the graph."""

import uuid
from datetime import timedelta
from typing import Any

import pytest

from app.entrypoints.api.shared.bridges.enrichment_item_fields import GraphItemFields
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.new_choices import NewChoice
from app.modules.enrichment.domain.new_fields import NewField
from app.modules.enrichment.domain.review import ItemChanges, build_changes
from app.modules.enrichment.domain.undo import build_undo
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.application.update_node import UpdateNode
from app.modules.graph.application.update_node_type import UpdateNodeType
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import StaleVersionError
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork

ME, YOU = uuid.uuid4(), uuid.uuid4()


def _schema(**properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": properties,
    }


async def _world() -> tuple[GraphItemFields, uuid.UUID, uuid.UUID]:
    repos = build_in_memory_graph_repos()
    media = NodeType.create(
        owner_id=ME,
        slug="media",
        label="Media",
        attributes_schema=_schema(
            pages={"title": "Pages", "type": "number"},
            old={
                "title": "Old",
                "type": "string",
                "x-menagerist": {"archived": True},
            },
        ),
    )
    book = NodeType.create(
        owner_id=ME,
        slug="book",
        label="Book",
        parent="media",
        attributes_schema=_schema(
            published={
                "title": "Published",
                "type": "string",
                "x-menagerist": {"kind": "partialdate"},
            },
            bought={"title": "Bought", "type": "string", "format": "date"},
            rating={
                "title": "Rating",
                "type": "number",
                "x-menagerist": {"kind": "rating"},
            },
            read={"title": "Read", "type": "boolean"},
        ),
    )
    await repos.node_types.add(media)
    await repos.node_types.add(book)
    typed = Node.create(
        owner_id=ME,
        name="Dune",
        type="book",
        description="Sand.",
        attributes={"pages": 412},
        tags=["classic"],
    )
    untyped = Node.create(owner_id=ME, name="Loose")
    await repos.nodes.add(typed)
    await repos.nodes.add(untyped)
    update = UpdateNode(InMemoryUnitOfWork(repos), InMemoryAccessGuard())
    return GraphItemFields(repos, update), typed.id, untyped.id


async def test_an_items_values_and_version_are_read() -> None:
    """Name, description, tags and details, with the version a later write checks."""
    items, typed, _ = await _world()

    snapshot = await items.get(typed, scope=ContentFilter.of(ME))

    assert snapshot is not None
    assert (snapshot.name, snapshot.description) == ("Dune", "Sand.")
    assert (snapshot.tags, snapshot.attributes) == (["classic"], {"pages": 412})
    assert snapshot.version.tzinfo is not None


async def test_the_fields_offered_are_the_cores_and_those_a_value_can_fill() -> None:
    """Core fields, the type's own and its parent's that a value can fill."""
    items, typed, _ = await _world()

    snapshot = await items.get(typed, scope=ContentFilter.of(ME))

    assert snapshot is not None
    assert {k: (f.kind, f.label) for k, f in snapshot.fields.items()} == {
        "name": (TargetKind.TEXT, "Name"),
        "description": (TargetKind.LONGTEXT, "Description"),
        "tags": (TargetKind.TAGS, "Tags"),
        "pages": (TargetKind.NUMBER, "Pages"),
        "published": (TargetKind.PARTIAL_DATE, "Published"),
        "bought": (TargetKind.DATE, "Bought"),
    }


async def test_an_item_with_no_type_offers_only_the_core_fields() -> None:
    """There are no custom fields to fill."""
    items, _, untyped = await _world()

    snapshot = await items.get(untyped, scope=ContentFilter.of(ME))

    assert snapshot is not None
    assert set(snapshot.fields) == {"name", "description", "tags"}


async def test_another_persons_item_cannot_be_read() -> None:
    """Scope decides what exists."""
    items, typed, _ = await _world()

    assert await items.get(typed, scope=ContentFilter.of(YOU)) is None
    assert await items.get(uuid.uuid4(), scope=ContentFilter.of(ME)) is None


ACTOR = Actor(id=ME, roles=frozenset({"member"}))


async def test_changes_are_written_and_the_new_version_returned() -> None:
    """Name, tags and details are saved, and the snapshot is the item as it now is."""
    items, typed, _ = await _world()
    before = await items.get(typed, scope=ContentFilter.of(ME))
    assert before is not None

    after = await items.write(
        typed,
        ItemChanges(
            name="Dune (1965)",
            description=None,
            tags=["classic", "sci-fi"],
            attributes={"pages": 500},
        ),
        expected_version=before.version,
        actor=ACTOR,
    )

    assert after.name == "Dune (1965)"
    assert (after.description, after.tags) == ("Sand.", ["classic", "sci-fi"])
    assert after.attributes == {"pages": 500}
    assert after.version >= before.version
    assert "pages" in after.fields


async def test_a_write_for_a_run_is_recorded_under_the_run() -> None:
    """The item's history then groups it with the run's other writes."""
    items, typed, _ = await _world()
    before = await items.get(typed, scope=ContentFilter.of(ME))
    assert before is not None
    run = uuid.uuid7()

    await items.write(
        typed,
        ItemChanges(name="Dune (1965)", description=None, tags=None, attributes=None),
        expected_version=before.version,
        actor=ACTOR,
        run_id=run,
    )

    assert items._repos.history is not None
    entries = await items._repos.history.list_for_run(run, scope=ContentFilter.of(ME))
    assert [e.cause.value for e in entries] == ["enrichment"]


async def test_a_write_against_an_old_version_is_refused() -> None:
    """The item moved on since it was read, so nothing is written."""
    items, typed, _ = await _world()
    before = await items.get(typed, scope=ContentFilter.of(ME))
    assert before is not None

    with pytest.raises(StaleVersionError):
        await items.write(
            typed,
            ItemChanges(name="Stolen", description=None, tags=None, attributes=None),
            expected_version=before.version - timedelta(seconds=5),
            actor=ACTOR,
        )

    unchanged = await items.get(typed, scope=ContentFilter.of(ME))
    assert unchanged is not None
    assert unchanged.name == "Dune"


async def test_an_items_own_fields_can_be_filled_too() -> None:
    """They are read with the type's, marked as the item's alone, and written."""
    repos = build_in_memory_graph_repos()
    node = Node.create(
        owner_id=ME,
        name="Loose",
        extra_schema=_schema(
            writer={"title": "Written by", "type": "string"},
            gone={
                "title": "Gone",
                "type": "string",
                "x-menagerist": {"archived": True},
            },
        ),
    )
    await repos.nodes.add(node)
    update = UpdateNode(InMemoryUnitOfWork(repos), InMemoryAccessGuard())
    items = GraphItemFields(repos, update)
    mine = ContentFilter.of(ME)

    found = await items.get(node.id, scope=mine)

    assert found is not None
    assert list(found.fields) == ["name", "description", "tags", "writer"]
    assert (found.fields["writer"].own, found.fields["name"].own) == (True, False)
    written = await items.write(
        node.id,
        ItemChanges(
            name=None, description=None, tags=None, attributes={"writer": "Herbert"}
        ),
        expected_version=found.version,
        actor=Actor(id=ME, roles=frozenset({"member"})),
    )
    assert written.attributes == {"writer": "Herbert"}


async def test_a_field_can_be_added_to_an_item_and_taken_away_again() -> None:
    """It gets the shape the editor would give it."""
    repos = build_in_memory_graph_repos()
    node = Node.create(owner_id=ME, name="Loose")
    await repos.nodes.add(node)
    update = UpdateNode(InMemoryUnitOfWork(repos), InMemoryAccessGuard())
    items = GraphItemFields(repos, update)
    mine, me = ContentFilter.of(ME), Actor(id=ME, roles=frozenset({"member"}))
    before = await items.get(node.id, scope=mine)
    assert before is not None
    writers = NewField(key="writers", label="Writers", kind=TargetKind.ORDERED_LIST)
    item = before.with_new_fields([writers])
    changes = build_changes(item, {"writers": ["Herbert"]})

    added = await items.write(node.id, changes, expected_version=item.version, actor=me)

    assert (added.fields["writers"].own, added.fields["writers"].new) == (True, False)
    assert added.own_schema is not None
    assert added.own_schema["properties"]["writers"]["items"] == {"type": "string"}

    undone = await items.write(
        node.id, build_undo(item, changes), expected_version=added.version, actor=me
    )

    assert ("writers" in undone.fields, undone.attributes) == (False, {})


async def test_keys_the_item_uses_for_other_things_are_reserved() -> None:
    """Archived fields and kinds enrichment cannot write still hold their keys."""
    items, typed, _ = await _world()

    found = await items.get(typed, scope=ContentFilter.of(ME))

    assert found is not None
    assert {"old", "rating", "read"} <= found.reserved


async def test_a_choice_field_is_offered_with_its_choices() -> None:
    """Its own, or a saved list's; one with none to offer cannot be filled."""
    list_id = str(uuid.uuid4())

    class _Lists:
        async def options(self, wanted: str) -> list[str] | None:
            return ["English", "French"] if wanted == list_id else []

    repos = build_in_memory_graph_repos()
    node = Node.create(
        owner_id=ME,
        name="Dune",
        extra_schema=_schema(
            format={"type": "string", "enum": ["Hardback", "Paperback"]},
            genres={"type": "array", "items": {"type": "string", "enum": ["Sci-fi"]}},
            language={
                "type": "string",
                "x-menagerist": {"kind": "choice", "list": list_id},
            },
            empty={"type": "string", "x-menagerist": {"kind": "choice"}},
        ),
    )
    await repos.nodes.add(node)
    update = UpdateNode(InMemoryUnitOfWork(repos), InMemoryAccessGuard())
    items = GraphItemFields(repos, update, _Lists())

    found = await items.get(node.id, scope=ContentFilter.of(ME))

    assert found is not None
    assert {
        key: info.options for key, info in found.fields.items() if info.options
    } == {
        "format": ("Hardback", "Paperback"),
        "genres": ("Sci-fi",),
        "language": ("English", "French"),
    }
    assert "empty" in found.reserved


async def test_a_new_choice_is_added_to_whichever_definition_has_the_field() -> None:
    """The type's, its parent's or the item's own, and then the value is written."""

    def choices(*options: str) -> dict[str, Any]:
        return {"type": "array", "items": {"type": "string", "enum": list(options)}}

    repos = build_in_memory_graph_repos()
    media = NodeType.create(
        owner_id=ME,
        slug="media",
        label="Media",
        attributes_schema=_schema(genres=choices("Drama")),
    )
    book = NodeType.create(
        owner_id=ME,
        slug="book",
        label="Book",
        parent="media",
        attributes_schema=_schema(format={"type": "string", "enum": ["Hardback"]}),
    )
    await repos.node_types.add(media)
    await repos.node_types.add(book)
    node = Node.create(
        owner_id=ME,
        name="Dune",
        type="book",
        extra_schema=_schema(shelf={"type": "string", "enum": ["Top"]}),
    )
    await repos.nodes.add(node)
    uow, guard = InMemoryUnitOfWork(repos), InMemoryAccessGuard()
    items = GraphItemFields(
        repos, UpdateNode(uow, guard), None, UpdateNodeType(uow, guard), guard
    )
    mine, me = ContentFilter.of(ME), Actor(id=ME, roles=frozenset({"member"}))
    found = await items.get(node.id, scope=mine)
    assert found is not None
    assert await items.may_add_type_choices(me) is True
    added = [
        NewChoice(target="genres", value="Western"),
        NewChoice(target="format", value="Paperback"),
        NewChoice(target="shelf", value="Bottom"),
    ]
    item = found.with_new_choices(added)
    changes = build_changes(
        item, {"genres": ["Western"], "format": "Paperback", "shelf": "Bottom"}
    )

    with pytest.raises(StaleVersionError):
        await items.write(
            node.id,
            changes,
            expected_version=found.version - timedelta(seconds=1),
            actor=me,
        )
    written = await items.write(
        node.id, changes, expected_version=found.version, actor=me
    )

    assert written.fields["genres"].options == ("Drama", "Western")
    assert written.fields["format"].options == ("Hardback", "Paperback")
    assert written.fields["shelf"].options == ("Top", "Bottom")
    assert written.attributes["shelf"] == "Bottom"


async def test_without_the_permission_no_type_gains_a_choice() -> None:
    """Nor where nothing that could change a type was given."""
    repos = build_in_memory_graph_repos()
    uow = InMemoryUnitOfWork(repos)
    me = Actor(id=ME, roles=frozenset({"member"}))
    denied = InMemoryAccessGuard(deny=True)
    update = UpdateNode(uow, InMemoryAccessGuard())

    refused = GraphItemFields(repos, update, None, UpdateNodeType(uow, denied), denied)

    assert await refused.may_add_type_choices(me) is False
    assert await GraphItemFields(repos, update).may_add_type_choices(me) is False
