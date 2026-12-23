"""Planning which of an earlier change's fields can be put back (#1328)."""

from app.modules.graph.domain.undo import REMOVE, SkipReason, plan_undo


def test_a_field_still_as_the_change_left_it_is_put_back() -> None:
    """Its old value comes back."""
    plan = plan_undo({"name": {"old": "Alien", "new": "Aliens"}}, {"name": "Aliens"})
    assert plan.restore == {"name": "Alien"}
    assert plan.skipped == ()


def test_a_field_added_by_the_change_is_taken_away() -> None:
    """No old value means it was not there."""
    plan = plan_undo({"attributes.year": {"new": 1979}}, {"attributes.year": 1979})
    assert plan.restore == {"attributes.year": REMOVE}


def test_a_field_removed_by_the_change_comes_back() -> None:
    """No new value means it was taken away, so it must still be absent."""
    change = {"attributes.year": {"old": 1979}}
    assert plan_undo(change, {}).restore == {"attributes.year": 1979}
    assert plan_undo(change, {"attributes.year": 2000}).skipped[0].reason == (
        SkipReason.CHANGED_SINCE
    )


def test_a_field_changed_since_is_left_and_reported() -> None:
    """Whoever changed it later keeps their value."""
    plan = plan_undo(
        {"name": {"old": "A", "new": "B"}, "tags": {"old": ["x"], "new": ["y"]}},
        {"name": "C", "tags": ["y"]},
    )
    assert plan.restore == {"tags": ["x"]}
    assert [(s.field, s.reason) for s in plan.skipped] == [
        ("name", SkipReason.CHANGED_SINCE)
    ]


def test_fields_can_be_narrowed() -> None:
    """Only the named fields are looked at; an unknown name is ignored."""
    changes = {"name": {"old": "A", "new": "B"}, "description": {"new": "d"}}
    plan = plan_undo(changes, {"name": "B", "description": "d"}, ["name", "nope"])
    assert plan.restore == {"name": "A"}
    assert plan.skipped == ()


def test_what_cannot_be_set_is_reported_not_undoable() -> None:
    """An unknown field, and a schema that was never there."""
    plan = plan_undo(
        {"other": {"new": 1}, "extra_schema": {"new": {"type": "object"}}},
        {"other": 1, "extra_schema": {"type": "object"}},
    )
    assert plan.restore == {}
    assert {s.reason for s in plan.skipped} == {SkipReason.NOT_UNDOABLE}
