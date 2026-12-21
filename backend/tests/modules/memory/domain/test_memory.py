"""The lists the app remembers, and what an entry of each may hold."""

from datetime import UTC, datetime, timedelta
from uuid import uuid7

import pytest

from app.modules.memory.domain.errors import (
    InvalidMemoryEntryError,
    UnknownMemoryListError,
)
from app.modules.memory.domain.memory import (
    LISTS,
    MAX_KEY_LENGTH,
    MAX_VALUE_LENGTH,
    MemoryEntry,
    newest_first,
    rule_for,
)

pytestmark = pytest.mark.fast

NOON = datetime(2026, 12, 20, 12, tzinfo=UTC)


def _entry(key: str, at: datetime, *, removed: bool = False) -> MemoryEntry:
    return MemoryEntry.create(
        owner_id=uuid7(),
        list_key="palette.searches",
        key=key,
        value={"text": key},
        at=at,
        removed=removed,
    )


def test_each_list_has_a_limit_and_an_unknown_one_is_refused() -> None:
    """Every list is bounded; a name that is not a list is not found."""
    assert {key: rule.limit for key, rule in LISTS.items()} == {
        "palette.searches": 6,
        "palette.opened": 6,
        "name_matches.dismissed": 500,
        "sources.waiting_seen": 1,
        "home.last_here": 1,
        "home.summary_dismissed": 1,
        "home.version_seen": 1,
    }
    with pytest.raises(UnknownMemoryListError, match=r"palette\.nope"):
        rule_for("palette.nope")


def test_an_entry_needs_its_fields_and_no_others() -> None:
    """A missing or stray field is refused, and the message names it."""
    rule = rule_for("palette.opened")
    rule.check("item:1", {"kind": "item", "ref": "1", "title": "Dune"})
    rule.check("item:1", {"kind": "item", "ref": "1", "title": "Dune", "type": "books"})

    with pytest.raises(InvalidMemoryEntryError, match="missing title"):
        rule.check("item:1", {"kind": "item", "ref": "1"})
    with pytest.raises(InvalidMemoryEntryError, match="unexpected extra"):
        rule.check("item:1", {"kind": "item", "ref": "1", "title": "x", "extra": "y"})


def test_a_field_with_choices_takes_only_those() -> None:
    """A result is an item or a collection, nothing else."""
    with pytest.raises(InvalidMemoryEntryError, match="kind must be one of"):
        rule_for("palette.opened").check(
            "page:1", {"kind": "page", "ref": "1", "title": "x"}
        )


def test_keys_and_values_are_bounded() -> None:
    """An entry cannot be made large, and a key cannot be blank."""
    rule = rule_for("palette.searches")
    with pytest.raises(InvalidMemoryEntryError, match="key must be"):
        rule.check("", {"text": "x"})
    with pytest.raises(InvalidMemoryEntryError, match="key must be"):
        rule.check_key("k" * (MAX_KEY_LENGTH + 1))
    with pytest.raises(InvalidMemoryEntryError, match="longer than"):
        rule.check("k", {"text": "x" * (MAX_VALUE_LENGTH + 1)})


def test_a_list_with_no_fields_takes_an_empty_value() -> None:
    """A turned-down suggestion is only its key."""
    rule_for("name_matches.dismissed").check("a:b", {})
    with pytest.raises(InvalidMemoryEntryError, match="unexpected"):
        rule_for("name_matches.dismissed").check("a:b", {"x": "y"})


def test_an_offer_replaces_the_entry_and_the_last_to_arrive_wins() -> None:
    """The version offered later replaces the one held, whatever it says."""
    entry = _entry("dune", NOON)

    entry.offer({}, NOON + timedelta(seconds=1), removed=True)
    assert entry.removed
    assert entry.at == NOON + timedelta(seconds=1)

    entry.offer({"text": "Dune"}, NOON + timedelta(seconds=2), removed=False)
    assert not entry.removed
    assert entry.value == {"text": "Dune"}


def test_entries_are_ordered_newest_first_with_ties_by_key() -> None:
    """Equal times keep one order, so a list never shuffles between reads."""
    older, newer = _entry("a", NOON), _entry("b", NOON + timedelta(seconds=1))
    tied = _entry("c", NOON + timedelta(seconds=1))

    assert [e.key for e in newest_first([older, newer, tied])] == ["c", "b", "a"]
