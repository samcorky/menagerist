"""The functions and field kinds the formula builder offers match the registry."""

import json
from typing import Any

import pytest

from app.modules.graph.domain.expression import ValueType, field_value_type
from app.modules.graph.domain.expression_functions import SIGNATURES
from app.platform.shared_data import shared_data_path

pytestmark = pytest.mark.fast

CONTRACT: dict[str, Any] = json.loads(
    shared_data_path("contracts/expression-functions.json").read_text("utf-8")
)


def test_the_builder_offers_every_function_and_only_those() -> None:
    """Names, parameter types and results are the registry's."""
    offered = {f["name"]: f for f in CONTRACT["functions"]}

    assert list(offered) == list(SIGNATURES)
    for name, signature in SIGNATURES.items():
        assert [p["type"] for p in offered[name]["params"]] == [
            p.value for p in signature.params
        ]
        assert offered[name]["result"] == signature.result.value


def test_every_phrase_names_each_of_its_parameters() -> None:
    """A phrase has a place for every parameter, so a preview can show them all."""
    for function in CONTRACT["functions"]:
        for index in range(len(function["params"])):
            assert f"{{{index}}}" in function["phrase"], function["name"]


def test_the_builder_reads_the_same_field_kinds() -> None:
    """A field kind is usable in the builder exactly when an expression can read it."""
    kinds = CONTRACT["field_kinds"]

    for kind, value_type in kinds.items():
        assert field_value_type(kind) is ValueType(value_type)
    assert field_value_type("rating") is None
    assert "rating" not in kinds


def test_the_types_named_are_the_ones_there_are() -> None:
    """The type words cover every type, and no other."""
    assert set(CONTRACT["types"]) == {t.value for t in ValueType}
