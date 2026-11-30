"""The settings page has a widget for every shape of setting the server sends.

`shared/contracts/settings-widgets.json` is read by this test and by
`frontend/tests/settings-widgets-contract.test.ts`. A setting whose schema is not one
of the listed shapes fails here, so a new type of setting cannot reach the page without
a widget (or a deliberate read-only entry) and a Save test.
"""

import json
from typing import Any

import pytest

from app.modules.settings.adapters.platform.deployment_catalogue import (
    deployment_catalogue,
)
from app.modules.settings.domain.setting import SettingScope
from app.platform.shared_data import shared_data_path

CONTRACT: dict[str, Any] = json.loads(
    shared_data_path("contracts/settings-widgets.json").read_text(encoding="utf-8")
)
SHAPES: list[dict[str, Any]] = CONTRACT["shapes"]


def _match(schema: dict[str, Any]) -> dict[str, Any]:
    meta = schema.get("x-menagerist", {})
    return {
        "type": schema["type"],
        "kind": meta.get("kind"),
        "enum": "enum" in schema,
    }


def _settings() -> list[tuple[str, dict[str, Any]]]:
    catalogue = deployment_catalogue()
    return [
        (descriptor.key, descriptor.schema)
        for scope in SettingScope
        for descriptor in catalogue.descriptors(scope)
    ]


@pytest.mark.parametrize(("key", "schema"), _settings())
def test_every_setting_has_a_listed_shape(key: str, schema: dict[str, Any]) -> None:
    """Add the shape to the contract, with a widget and cases, before such a setting."""
    assert _match(schema) in [shape["match"] for shape in SHAPES], key


def test_every_listed_shape_is_in_use() -> None:
    """A shape nothing produces is a widget case the server no longer needs."""
    in_use = [_match(schema) for _, schema in _settings()]

    assert [s["name"] for s in SHAPES if s["match"] not in in_use] == []
