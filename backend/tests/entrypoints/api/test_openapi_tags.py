"""The documented tag groups: every operation grouped, System and v1 last."""

from app.entrypoints.api import create_app


def _declared_and_used() -> tuple[list[str], set[str]]:
    schema = create_app().openapi()
    used = {
        tag
        for item in schema["paths"].values()
        for operation in item.values()
        for tag in operation.get("tags", [])
    }
    return [tag["name"] for tag in schema["tags"]], used


def test_every_tag_a_route_uses_is_declared() -> None:
    """An undeclared tag would sort after the declared groups."""
    declared, used = _declared_and_used()
    assert used - set(declared) == set()


def test_system_then_v1_come_last() -> None:
    """The version group is the last tag, preceded by System."""
    declared, _ = _declared_and_used()
    assert declared[-2:] == ["System", "v1"]


def test_every_operation_is_in_a_group_of_its_own_kind() -> None:
    """The version alone says nothing about what a route is for."""
    schema = create_app().openapi()
    ungrouped = [
        f"{method.upper()} {path}"
        for path, item in schema["paths"].items()
        for method, operation in item.items()
        if not set(operation.get("tags", [])) - {"v1"}
    ]
    assert ungrouped == []


def test_no_group_is_declared_and_empty() -> None:
    """A heading with nothing under it says something is missing."""
    declared, used = _declared_and_used()
    assert set(declared) - used == set()
