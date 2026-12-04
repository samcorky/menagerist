"""The one way two states of anything are compared for its history."""

import pytest

from app.shared_kernel.changes import Tracked, changes_between, snapshot, tracking


def test_only_changed_fields_are_kept_with_old_and_new() -> None:
    """A missing old means added, a missing new removed, apart from a null."""
    old = {"name": "Val", "nickname": "Iceman", "born": None}
    new = {"name": "Val Kilmer", "born": None, "died": None}

    assert changes_between(old, new) == {
        "name": {"old": "Val", "new": "Val Kilmer"},
        "nickname": {"old": "Iceman"},
        "died": {"new": None},
    }


def test_a_value_that_only_looks_equal_is_a_change() -> None:
    """True, 1 and 1.0 compare equal in Python but are different values."""
    assert changes_between({"a": True}, {"a": 1}) == {"a": {"old": True, "new": 1}}
    assert changes_between({"a": 1}, {"a": 1.0}) == {"a": {"old": 1, "new": 1.0}}


def test_a_difference_of_type_inside_a_list_or_object_counts() -> None:
    """The same rule applies however deep the value is."""
    assert changes_between({"a": [{"b": 1}]}, {"a": [{"b": True}]}) == {
        "a": {"old": [{"b": 1}], "new": [{"b": True}]}
    }
    assert changes_between({"a": [{"b": 1}]}, {"a": [{"b": 1}]}) == {}


def test_a_snapshot_is_flat_with_a_key_per_nested_field() -> None:
    """Each map's entries are told apart under its name; empty plain values go."""
    assert snapshot(
        {"name": "Alien", "description": "", "tags": [], "type": None, "year": 0},
        attributes={"director": "Scott", "seen": False},
    ) == {
        "name": "Alien",
        "year": 0,
        "attributes.director": "Scott",
        "attributes.seen": False,
    }


def test_a_snapshot_does_not_follow_what_it_was_taken_from() -> None:
    """It is a copy, so it can be compared with the thing afterwards."""
    tags = ["a"]
    rows = [{"title": "Heat"}]
    taken = snapshot({"tags": tags}, attributes={"films": rows})

    tags.append("b")
    rows[0]["title"] = "Willow"

    assert taken == {"tags": ["a"], "attributes.films": [{"title": "Heat"}]}


def test_tracking_reports_what_the_block_changed() -> None:
    """The state is taken before and after, so a caller cannot forget either."""
    thing = {"name": "Val", "tags": ["actor"]}

    with tracking(lambda: snapshot(thing)) as tracked:
        thing["name"] = "Val Kilmer"

    assert tracked.changes == {"name": {"old": "Val", "new": "Val Kilmer"}}


def test_tracking_a_block_that_changes_nothing_reports_nothing() -> None:
    """So a save that alters nothing leaves no entry."""
    thing = {"name": "Val"}

    with tracking(lambda: snapshot(thing)) as tracked:
        thing["name"] = "Val"

    assert tracked.changes == {}


def test_tracking_a_block_that_fails_reports_nothing_and_lets_the_error_out() -> None:
    """Nothing was written, so there is nothing to record."""
    thing = {"name": "Val"}

    seen: list[Tracked] = []

    def refused() -> None:
        with tracking(lambda: snapshot(thing)) as tracked:
            seen.append(tracked)
            thing["name"] = "changed"
            raise RuntimeError("refused")

    with pytest.raises(RuntimeError):
        refused()

    assert seen[0].changes == {}


def test_a_very_deep_value_is_copied_and_compared() -> None:
    """Stored data can be deeper than Python's recursion allows (#1069)."""

    def deep(leaf: int) -> dict[str, object]:
        value: dict[str, object] = {"leaf": leaf}
        for _ in range(20_000):
            value = {"and": [value]}
        return value

    held = {"definition": deep(1)}

    with tracking(lambda: snapshot(held)) as unchanged:
        held["definition"] = deep(1)
    with tracking(lambda: snapshot(held)) as changed:
        held["definition"] = deep(2)

    assert unchanged.changes == {}
    assert list(changed.changes) == ["definition"]
