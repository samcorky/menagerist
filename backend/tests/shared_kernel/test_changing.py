"""An entity's time moves only when the entity really changes (#1069)."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from app.shared_kernel.mixins import Identifiable, Timestamped

PAST = datetime(2020, 1, 1, tzinfo=UTC)


@dataclass(kw_only=True, eq=False)
class _Thing(Identifiable, Timestamped):
    name: str = "Alien"
    tags: list[str] = field(default_factory=list)


def _thing() -> _Thing:
    return _Thing(id=uuid.uuid7(), created_at=PAST, updated_at=PAST)


def test_a_block_that_changes_a_field_moves_the_time() -> None:
    """A real change is stamped."""
    thing = _thing()

    with thing.changing():
        thing.name = "Aliens"

    assert thing.updated_at > PAST


def test_a_block_that_changes_nothing_keeps_the_time() -> None:
    """Writing back what is already there is not a change."""
    thing = _thing()

    with thing.changing():
        thing.name = "Alien"
        thing.tags = []

    assert thing.updated_at == PAST


def test_a_change_inside_a_list_is_seen() -> None:
    """The state before is a copy, not the same list."""
    thing = _thing()

    with thing.changing():
        thing.tags.append("horror")

    assert thing.updated_at > PAST


def test_a_refused_change_keeps_the_time() -> None:
    """Nothing is stamped when the block raises."""
    thing = _thing()

    def refused() -> None:
        with thing.changing():
            thing.name = "half done"
            raise RuntimeError("refused")

    with pytest.raises(RuntimeError):
        refused()

    assert thing.updated_at == PAST
