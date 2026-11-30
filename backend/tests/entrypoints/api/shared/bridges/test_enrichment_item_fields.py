"""The enrichment module's view of an item, read through the graph."""

import uuid
from typing import Any

from app.entrypoints.api.shared.bridges.enrichment_item_fields import GraphItemFields
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.shared_kernel.content_filter import ContentFilter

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
    return GraphItemFields(repos), typed.id, untyped.id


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
