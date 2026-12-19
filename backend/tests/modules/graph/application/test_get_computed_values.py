"""An item's computed fields, worked out on read."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.modules.graph.adapters.persistence.in_memory_edge_repository import (
    InMemoryEdgeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_edge_type_repository import (
    InMemoryEdgeTypeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_repository import (
    InMemoryNodeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_type_repository import (
    InMemoryNodeTypeRepository,
)
from app.modules.graph.application.get_computed_values import (
    ComputedValue,
    GetComputedValues,
    GetComputedValuesQuery,
    compute_values,
)
from app.modules.graph.domain.errors import NodeNotFoundError
from app.modules.graph.domain.expression import ValueType
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.field_shapes import PARTIAL_DATE_PATTERN

OWNER = uuid.UUID(int=1)
TODAY = date(2026, 6, 15)
BORN: dict[str, Any] = {"type": "string", "pattern": PARTIAL_DATE_PATTERN}


def _field(key: str) -> dict[str, Any]:
    return {"op": "field", "key": key}


def _call(fn: str, *args: object) -> dict[str, Any]:
    return {"op": "call", "fn": fn, "args": list(args)}


def _computed(node: object, result: str = "number", **more: object) -> dict[str, Any]:
    return {
        "x-menagerist": {
            "kind": "computed",
            "result": result,
            "expression": {"v": 1, "expr": node},
            **more,
        }
    }


SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "born": BORN,
        "age": _computed(_call("age", _field("born"))),
        "next": _computed(
            _call("add", _field("age"), {"op": "literal", "type": "number", "value": 1})
        ),
    },
}


def test_an_age_is_worked_out_and_marked_approximate_from_a_year() -> None:
    """A birth year gives whole years, approximate; a whole date does not."""
    year = compute_values(SCHEMA, {"born": "1990"}, TODAY)
    day = compute_values(SCHEMA, {"born": "1990-06-15"}, TODAY)

    assert year[0] == ComputedValue(
        key="age", type=ValueType.NUMBER, value=Decimal(36), approximate=True
    )
    assert day[0] == ComputedValue(key="age", type=ValueType.NUMBER, value=Decimal(36))


def test_a_field_may_be_worked_out_from_another_that_is() -> None:
    """The next age is one more than the age, however the fields are ordered."""
    values = {v.key: v for v in compute_values(SCHEMA, {"born": "1990"}, TODAY)}

    assert values["next"].value == Decimal(37)
    assert values["next"].approximate


def test_a_field_listed_before_what_it_reads_still_sees_it() -> None:
    """The order the fields are written in does not matter."""
    schema = {
        "properties": {
            "next": SCHEMA["properties"]["next"],
            "age": SCHEMA["properties"]["age"],
            "born": BORN,
        }
    }

    values = {
        v.key: v.value for v in compute_values(schema, {"born": "1990-01-01"}, TODAY)
    }

    assert values == {"next": Decimal(37), "age": Decimal(36)}


def test_a_missing_birthday_gives_a_missing_age() -> None:
    """No input, no value, and nothing is made up."""
    values = compute_values(SCHEMA, {}, TODAY)

    assert [v.value for v in values] == [None, None]


def test_an_archived_computed_field_is_left_out() -> None:
    """A hidden field is not worked out."""
    schema = {
        "properties": {
            "born": BORN,
            "age": _computed(_call("age", _field("born")), archived=True),
        }
    }

    assert compute_values(schema, {"born": "1990"}, TODAY) == []


@pytest.mark.parametrize("schema", [None, {}, {"properties": []}, {"properties": {}}])
def test_a_schema_with_no_fields_gives_nothing(schema: dict[str, Any] | None) -> None:
    """There is nothing to work out."""
    assert compute_values(schema, {}, TODAY) == []


def test_a_stored_definition_that_no_longer_fits_gives_a_missing_value() -> None:
    """A field it read has gone: that one is missing and the rest still work."""
    schema = {
        "properties": {
            "born": BORN,
            "stale": _computed(_call("age", _field("gone"))),
            "bad": {"x-menagerist": {"kind": "computed", "result": "number"}},
            "age": _computed(_call("age", _field("born"))),
        }
    }

    values = {v.key: v.value for v in compute_values(schema, {"born": "1990"}, TODAY)}

    assert values == {"stale": None, "bad": None, "age": Decimal(36)}


def test_stored_fields_that_read_each_other_give_missing_values() -> None:
    """Saving refuses a loop, but old data must not hang a read."""
    schema = {
        "properties": {
            "a": _computed(_call("add", _field("b"), _field("b"))),
            "b": _computed(_call("add", _field("a"), _field("a"))),
            "c": _computed(_call("add", _field("c"), _field("c"))),
        }
    }

    assert [v.value for v in compute_values(schema, {}, TODAY)] == [None, None, None]


def _repos() -> tuple[GraphRepos, InMemoryNodeRepository, InMemoryNodeTypeRepository]:
    nodes, types = InMemoryNodeRepository(), InMemoryNodeTypeRepository()
    repos = GraphRepos(
        nodes=nodes,
        edges=InMemoryEdgeRepository(),
        node_types=types,
        edge_types=InMemoryEdgeTypeRepository(),
    )
    return repos, nodes, types


async def test_the_use_case_works_values_out_as_of_today() -> None:
    """An item of a type with an age gets it, counted to today."""
    repos, nodes, types = _repos()
    await types.add(
        NodeType.create(
            owner_id=OWNER, slug="person", label="Person", attributes_schema=SCHEMA
        )
    )
    node = Node.create(
        owner_id=OWNER, name="Ada", type="person", attributes={"born": "1990-06-16"}
    )
    await nodes.add(node)

    values = await GetComputedValues(
        repos, InMemoryAccessGuard(), today=lambda: TODAY
    ).handle(GetComputedValuesQuery(node_id=node.id), SYSTEM_ACTOR)

    assert values[0].value == Decimal(35)


async def test_a_subtype_works_out_a_field_its_parent_defines() -> None:
    """Inherited computed fields are worked out for the subtype's items."""
    repos, nodes, types = _repos()
    await types.add(
        NodeType.create(
            owner_id=OWNER, slug="person", label="Person", attributes_schema=SCHEMA
        )
    )
    await types.add(
        NodeType.create(owner_id=OWNER, slug="author", label="Author", parent="person")
    )
    node = Node.create(
        owner_id=OWNER, name="Ada", type="author", attributes={"born": "1990-01-01"}
    )
    await nodes.add(node)

    values = await GetComputedValues(repos, InMemoryAccessGuard()).handle(
        GetComputedValuesQuery(node_id=node.id), SYSTEM_ACTOR
    )

    assert [v.key for v in values] == ["age", "next"]


async def test_an_untyped_item_or_one_of_a_missing_type_has_none() -> None:
    """No type, no computed fields."""
    repos, nodes, _types = _repos()
    untyped = Node.create(owner_id=OWNER, name="A")
    lost = Node.create(owner_id=OWNER, name="B", type="gone")
    await nodes.add(untyped)
    await nodes.add(lost)
    use_case = GetComputedValues(repos, InMemoryAccessGuard())

    for node in (untyped, lost):
        assert (
            await use_case.handle(GetComputedValuesQuery(node_id=node.id), SYSTEM_ACTOR)
            == []
        )


async def test_a_missing_item_is_not_found() -> None:
    """The item must exist."""
    repos, _nodes, _types = _repos()

    with pytest.raises(NodeNotFoundError):
        await GetComputedValues(repos, InMemoryAccessGuard()).handle(
            GetComputedValuesQuery(node_id=uuid.uuid4()), SYSTEM_ACTOR
        )
