"""Something a scan of a person's collection found for them to act on or set aside."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Final

from app.shared_kernel.mixins import Identifiable, Owned, Timestamped

# A gap is only worth saying once a person has more than one of the group: owning a
# single film by a director with fifty says nothing about what they collect.
MIN_OWNED: Final = 2
# Sources show at most this many records of a group, so a full group may have more.
GROUP_CAP: Final = 20
# What a finding keeps of the records that are missing.
MAX_MISSING: Final = GROUP_CAP

# The groups a source states as the works of one hub (a collection, a director, an
# author): the hub's own page lists them all, so what is missing can be counted.
GAP_HUBS: Final = frozenset(
    {
        ("tmdb", "collection"),
        ("tmdb", "directors"),
        ("tmdb", "creators"),
        ("open_library", "authors"),
    }
)


class CollectionFindingKind(StrEnum):
    """What a finding says."""

    GAP = "gap"
    CONNECTION = "connection"


@dataclass(frozen=True, kw_only=True)
class MissingRecord:
    """A record of a source that the person does not have, as shown to them."""

    external_id: str
    title: str
    details: tuple[str, ...] = ()
    image: str | None = None
    url: str | None = None


def is_gap(*, owned: int, listed: int) -> bool:
    """Whether the person has several of a group's records but not all of them."""
    return owned >= MIN_OWNED and owned < listed


@dataclass(kw_only=True, eq=False)
class CollectionFinding(Identifiable, Owned, Timestamped):
    """What a person has of one hub's works, and what they lack.

    A finding is identified by the hub and the kind of work (`key`), so scanning again
    refreshes it rather than adding another, and a person's dismissal outlasts it.
    `owned_item_ids` are their items that are among the works.

    A connection finding says that several people the person has appear in one of
    their items (a film's cast): `item_id` is that item, `owned_item_ids` the people
    it is not yet connected to, and `missing` names them as the source does.
    """

    kind: CollectionFindingKind
    provider: str
    hub_kind: str
    hub_id: str
    hub_title: str
    group_label: str
    work_kind: str
    have: int
    total: int
    at_least: bool
    missing: tuple[MissingRecord, ...]
    owned_item_ids: tuple[uuid.UUID, ...]
    dismissed_at: datetime | None = None
    # For a connection: the item the people belong with.
    item_id: uuid.UUID | None = None

    @property
    def key(self) -> tuple[str, str, str, str]:
        """What makes it the same finding on the next scan."""
        return (self.provider, self.hub_kind, self.hub_id, self.work_kind)

    @property
    def is_dismissed(self) -> bool:
        """Whether the person has set it aside."""
        return self.dismissed_at is not None

    @classmethod
    def create(
        cls,
        owner_id: uuid.UUID,
        *,
        provider: str,
        hub_kind: str,
        hub_id: str,
        hub_title: str,
        group_label: str,
        work_kind: str,
        have: int,
        total: int,
        at_least: bool,
        missing: tuple[MissingRecord, ...],
        owned_item_ids: tuple[uuid.UUID, ...],
        kind: CollectionFindingKind = CollectionFindingKind.GAP,
        item_id: uuid.UUID | None = None,
    ) -> CollectionFinding:
        """Record what a scan found for `owner_id`."""
        now = datetime.now(UTC)
        return cls(
            id=uuid.uuid7(),
            owner_id=owner_id,
            kind=kind,
            item_id=item_id,
            provider=provider,
            hub_kind=hub_kind,
            hub_id=hub_id,
            hub_title=hub_title,
            group_label=group_label,
            work_kind=work_kind,
            have=have,
            total=total,
            at_least=at_least,
            missing=missing[:MAX_MISSING],
            owned_item_ids=owned_item_ids,
            created_at=now,
            updated_at=now,
        )

    def refresh(
        self,
        *,
        hub_title: str,
        have: int,
        total: int,
        at_least: bool,
        missing: tuple[MissingRecord, ...],
        owned_item_ids: tuple[uuid.UUID, ...],
        item_id: uuid.UUID | None = None,
    ) -> None:
        """Take what a later scan found, leaving a dismissal as it was."""
        self.hub_title = hub_title
        self.have = have
        self.total = total
        self.at_least = at_least
        self.missing = missing[:MAX_MISSING]
        self.owned_item_ids = owned_item_ids
        if item_id is not None:
            self.item_id = item_id
        self.touch()

    def dismiss(self, now: datetime) -> None:
        """Set it aside; a later scan does not bring it back."""
        self.dismissed_at = now
        self.touch()

    def restore(self) -> None:
        """Bring a dismissed finding back."""
        self.dismissed_at = None
        self.touch()
