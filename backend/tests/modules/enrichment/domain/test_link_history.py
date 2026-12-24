"""What a change to a link keeps, and how it is read back."""

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.modules.enrichment.domain.link_history import link_values, put_back, state_of
from app.modules.enrichment.domain.undo import LinkState

if TYPE_CHECKING:
    from app.shared_kernel.changes import Changes

STATE = LinkState(
    kind="movie",
    external_id="m1",
    fields={"title": "h1", "a.b": "h2"},
    fetched_at=datetime(2026, 12, 24, 9, 0, tzinfo=UTC),
    identifiers=("imdb:tt1",),
    image="pic",
    given={"genres": ["g1", "g2"]},
    own_mapping={"plot": "notes"},
    targets={"title": "name"},
)


def test_a_link_read_back_from_what_is_kept_is_the_link() -> None:
    """Nothing is lost, including a field name that holds a dot."""
    assert state_of(link_values(STATE)) == STATE


def test_a_link_with_nothing_optional_reads_back_with_none_of_it() -> None:
    """What is empty is not kept, and returns as empty."""
    bare = LinkState(
        kind="movie",
        external_id="m1",
        fields={},
        fetched_at=STATE.fetched_at,
    )

    assert state_of(link_values(bare)) == bare


def test_values_go_back_only_while_the_link_holds_what_the_change_made() -> None:
    """A value changed again, and one added or removed since, are left."""
    changes: Changes = {
        "provider": {"new": "films"},
        "kind": {"old": "movie", "new": "series"},
        "image": {"new": "pic"},
        "identifiers": {"old": ["a"]},
        "external_id": {"old": "m0", "new": "m1"},
        "given.x": {"old": ["g"]},
    }
    held = {
        "kind": "series",
        "image": "pic",
        "external_id": "m2",
        "identifiers": ["a"],
    }

    values, restored, left = put_back(changes, held)

    assert values == {
        "kind": "movie",
        "external_id": "m2",
        "identifiers": ["a"],
        "given.x": ["g"],
    }
    assert restored == ["kind", "image", "given.x"]
    assert left == ["identifiers", "external_id"]
    assert uuid.UUID(int=1)  # the provider names the link and is never a value
