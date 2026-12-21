"""What the app keeps on a person's behalf: short lists, newest first, bounded.

A setting is a choice a person makes and replaces whole. A list here grows as the
person uses the app (what they searched for, which suggestions they turned down), so it
is merged entry by entry across devices and its oldest entries are dropped past a limit.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final
from uuid import UUID, uuid7

from app.modules.memory.domain.errors import (
    InvalidMemoryEntryError,
    UnknownMemoryListError,
)

MAX_KEY_LENGTH: Final = 300
MAX_VALUE_LENGTH: Final = 300
# The most entries one sync may carry, so a request stays small whatever the list.
MAX_OFFERED: Final = 1000


@dataclass(frozen=True, kw_only=True)
class MemoryListRule:
    """One list: how many entries it keeps and what an entry's value may hold."""

    key: str
    limit: int
    required: frozenset[str] = frozenset()
    optional: frozenset[str] = frozenset()
    # A field that may only take certain texts, by field name.
    choices: Mapping[str, frozenset[str]] = field(default_factory=dict)

    def check_key(self, entry_key: str) -> None:
        """Refuse a key that cannot name an entry."""
        if not entry_key or len(entry_key) > MAX_KEY_LENGTH:
            msg = f"the key must be 1 to {MAX_KEY_LENGTH} characters"
            raise InvalidMemoryEntryError(self.key, msg)

    def check(self, entry_key: str, value: Mapping[str, str]) -> None:
        """Refuse an entry that does not fit this list."""
        self.check_key(entry_key)
        missing = self.required - value.keys()
        if missing:
            msg = f"missing {', '.join(sorted(missing))}"
            raise InvalidMemoryEntryError(self.key, msg)
        stray = value.keys() - self.required - self.optional
        if stray:
            msg = f"unexpected {', '.join(sorted(stray))}"
            raise InvalidMemoryEntryError(self.key, msg)
        for name, text in value.items():
            if len(text) > MAX_VALUE_LENGTH:
                msg = f"{name} is longer than {MAX_VALUE_LENGTH} characters"
                raise InvalidMemoryEntryError(self.key, msg)
            allowed = self.choices.get(name)
            if allowed is not None and text not in allowed:
                msg = f"{name} must be one of {', '.join(sorted(allowed))}"
                raise InvalidMemoryEntryError(self.key, msg)


# The lists that exist. A new one is a line here; the store needs nothing else.
LISTS: Final[Mapping[str, MemoryListRule]] = {
    rule.key: rule
    for rule in (
        # Recent searches from the search popup; an entry is the text searched.
        MemoryListRule(key="palette.searches", limit=6, required=frozenset({"text"})),
        # Results opened from the search popup; an entry is `kind:ref`.
        MemoryListRule(
            key="palette.opened",
            limit=6,
            required=frozenset({"kind", "ref", "title"}),
            optional=frozenset({"slug", "type"}),
            choices={"kind": frozenset({"item", "collection"})},
        ),
        # Name suggestions turned down; an entry is `item:suggested item`.
        MemoryListRule(key="name_matches.dismissed", limit=500),
        # When the page of what the runs left was last opened: one entry, `seen`.
        MemoryListRule(key="sources.waiting_seen", limit=1, required=frozenset({"at"})),
        # When the person was last using the app: one entry, `active`. Its time is the
        # server's, so the entry carries no value.
        MemoryListRule(key="home.last_here", limit=1),
        # When the person last dismissed "Since you were last here": one entry.
        MemoryListRule(key="home.summary_dismissed", limit=1),
        # The version of the app the person last had the summary tell them about.
        MemoryListRule(
            key="home.version_seen", limit=1, required=frozenset({"version"})
        ),
    )
}


def rule_for(list_key: str) -> MemoryListRule:
    """The rule of a list, or an error when there is no such list."""
    rule = LISTS.get(list_key)
    if rule is None:
        raise UnknownMemoryListError(list_key)
    return rule


@dataclass(kw_only=True, eq=False)
class MemoryEntry:
    """One remembered thing, or the mark that it was forgotten.

    A forgotten entry stays until it is dropped past the limit, so another device that
    still holds it is told to forget it. `at` is the server's time of the change, never
    a device's, so a device with a wrong clock cannot put entries out of order.
    """

    id: UUID
    owner_id: UUID
    list_key: str
    key: str
    value: dict[str, str]
    at: datetime
    removed: bool

    @classmethod
    def create(
        cls,
        *,
        owner_id: UUID,
        list_key: str,
        key: str,
        value: dict[str, str],
        at: datetime,
        removed: bool,
    ) -> MemoryEntry:
        """A new entry."""
        return cls(
            id=uuid7(),
            owner_id=owner_id,
            list_key=list_key,
            key=key,
            value=value,
            at=at,
            removed=removed,
        )

    def offer(self, value: dict[str, str], at: datetime, *, removed: bool) -> None:
        """Take an offered version: the last to arrive wins."""
        self.value = value
        self.at = at
        self.removed = removed


def newest_first(entries: list[MemoryEntry]) -> list[MemoryEntry]:
    """Entries ordered newest first, ties settled by key so the order is stable."""
    return sorted(entries, key=lambda e: (e.at, e.key), reverse=True)
