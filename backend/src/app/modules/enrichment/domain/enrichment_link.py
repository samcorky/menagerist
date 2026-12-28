"""Which outside record an item was matched to."""

import uuid
from collections.abc import Collection, Iterable, Mapping  # noqa: TC003
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from app.modules.enrichment.domain.combined_review import entry_key
from app.modules.enrichment.domain.errors import NothingToTakeBackError
from app.modules.enrichment.domain.provider import EnrichedRecord
from app.modules.enrichment.domain.review import ItemChanges
from app.modules.enrichment.domain.undo import LinkState
from app.shared_kernel.errors import ValidationError
from app.shared_kernel.field_hash import value_hash
from app.shared_kernel.mixins import Identifiable, Owned, Timestamped

if TYPE_CHECKING:
    from app.modules.enrichment.domain.review import ItemSnapshot


@dataclass(kw_only=True, eq=False)
class EnrichmentLink(Identifiable, Owned, Timestamped):
    """An item's match to one record of one provider.

    One link per item and provider; two items (two copies of one book) can share a
    record. `fields` holds a hash per field as last applied, so a later enrichment can
    tell what the person has edited from what the source has changed. It is a map, not
    a snapshot, so values can be kept alongside the hashes later. `identifiers` are the
    record's ids that other sources share (`imdb:tt0133093`), so the same thing found
    at another source is known to be this item.
    """

    item_id: uuid.UUID
    provider: str
    kind: str
    external_id: str
    fields: dict[str, str]
    fetched_at: datetime
    identifiers: tuple[str, ...] = ()
    # The source's reference to a picture of the record (`image` of its candidate), so a
    # card can show it without asking the source; None when the record has none.
    image: str | None = None
    # By list field, the digest of every entry this source has given the item.
    given: dict[str, list[str]] = field(default_factory=dict)
    # Where this source's fields go among the item's own fields, by source field. The
    # type's sources cannot hold these, since its other items do not have them.
    own_mapping: dict[str, str] = field(default_factory=dict)
    # The item field each applied source field went to, to say what the source gave.
    targets: dict[str, str] = field(default_factory=dict)
    # The record as the source last gave it (with when it was asked, `read_at`), so
    # what it knows can be shown without asking it again. None where its terms do not
    # let it be kept, and left out of the link's history (`state`).
    kept: EnrichedRecord | None = None

    @classmethod
    def create(
        cls,
        owner_id: uuid.UUID,
        item_id: uuid.UUID,
        provider: str,
        kind: str,
        external_id: str,
        fields: Mapping[str, str],
    ) -> EnrichmentLink:
        """Link `owner_id`'s `item_id` to a provider's record, generating its id."""
        now = datetime.now(UTC)
        return cls(
            id=uuid.uuid7(),
            owner_id=owner_id,
            item_id=item_id,
            provider=provider,
            kind=kind,
            external_id=external_id,
            fields=dict(fields),
            fetched_at=now,
            created_at=now,
            updated_at=now,
        )

    @property
    def applied_at(self) -> datetime | None:
        """When values were last applied to the item, or `None` for a match alone.

        An apply leaves digests, so a link without them has only matched.
        """
        return self.fetched_at if self.fields else None

    def record_fetch(self, external_id: str, fields: Mapping[str, str]) -> None:
        """Record a fetch: the id the source resolved to, and what was applied.

        A source that merged the record answers with the surviving id, so the link
        follows it.
        """
        self.external_id = external_id
        self.fields = dict(fields)
        self.fetched_at = datetime.now(UTC)
        self.touch()

    def relink(self, kind: str, external_id: str, fields: Mapping[str, str]) -> None:
        """Point the link at a different record the person chose."""
        self.kind = kind
        self.record_fetch(external_id, fields)

    def record_apply(
        self,
        kind: str,
        external_id: str,
        hashes: Mapping[str, str],
        *,
        previous_id: str | None = None,
    ) -> None:
        """Record that fields were applied from a record, with their digests.

        From the record the link is already for, the digests join those kept from
        earlier applies. `previous_id` is the id the record was asked for by, when the
        source has since answered with another (a merged record). From any other
        record the old digests say nothing, so the history starts over.
        """
        if (previous_id or external_id) == self.external_id:
            self.record_fetch(external_id, {**self.fields, **hashes})
        else:
            self.relink(kind, external_id, hashes)

    def keep(self, record: EnrichedRecord) -> None:
        """Keep the record as the source gave it, if it is the one this link is for.

        One with no `read_at` was just asked for, so it is dated now. A copy older than
        the one kept of the same record (a cached answer read before the last refresh)
        is ignored, so what is kept only moves forward; one kept of another record, as
        after the link moved, is always replaced.
        """
        if record.external_id != self.external_id or record.kind != self.kind:
            return
        read_at = record.read_at or datetime.now(UTC)
        if self._holds_this_record() and self.kept is not None:
            before = self.kept.read_at
            if before is not None and read_at < before:
                return
        with self.changing():
            self.kept = replace(record, read_at=read_at)

    def _holds_this_record(self) -> bool:
        """Whether what is kept is of the record this link is for."""
        return (
            self.kept is not None
            and self.kept.external_id == self.external_id
            and self.kept.kind == self.kind
        )

    def drop_kept(self) -> None:
        """Forget the kept record: it is too old to keep, or no longer allowed."""
        with self.changing():
            self.kept = None

    def kept_expired(self, keep_for: timedelta | None) -> bool:
        """Whether the kept record is older than the source's terms let it be."""
        read_at = self.kept.read_at if self.kept is not None else None
        return (
            keep_for is not None
            and read_at is not None
            and datetime.now(UTC) - read_at > keep_for
        )

    def know(self, identifiers: Iterable[str]) -> None:
        """Keep the record's shared identifiers, each once, in order."""
        with self.changing():
            self.identifiers = tuple(sorted(set(identifiers)))

    def see_picture(self, image: str | None) -> None:
        """Keep the picture the record offers, or forget it when there is none."""
        with self.changing():
            self.image = image

    def remember(self, given: Mapping[str, Iterable[str]]) -> None:
        """Keep the digests of the list entries the source has given, each once.

        They outlast a change of record: an entry the person removed stays removed.
        """
        with self.changing():
            merged = dict(self.given)
            for target, keys in given.items():
                if found := {*merged.get(target, ()), *keys}:
                    merged[target] = sorted(found)
            self.given = merged

    def place(self, placed: Mapping[str, str], *, own: Collection[str]) -> None:
        """Keep, of the places chosen for source fields, those in `own` fields.

        A source field placed anywhere else is no longer kept; one not in `placed`
        is left as it was.
        """
        with self.changing():
            kept = {k: v for k, v in self.own_mapping.items() if k not in placed}
            kept.update({k: v for k, v in placed.items() if v in own})
            self.own_mapping = kept

    def attribute(self, placed: Mapping[str, str]) -> None:
        """Keep which item field each applied source field went to."""
        with self.changing():
            known = {**self.targets, **placed}
            self.targets = {k: v for k, v in known.items() if k in self.fields}

    def gave(self, item: ItemSnapshot) -> list[str]:
        """Return the item's fields that still hold what this source gave them.

        A single value counts while it is the one applied, and a list while it has an
        entry the source gave. They come in the item's own order of fields.
        """
        found = {
            target
            for source_field, target in self.targets.items()
            if (current := item.current(target)) is not None
            and value_hash(current) == self.fields.get(source_field)
        }
        for target, keys in self.given.items():
            current = item.current(target)
            if isinstance(current, list) and any(entry_key(e) in keys for e in current):
                found.add(target)
        return [key for key in item.fields if key in found]

    def state(self) -> LinkState:
        """Return the link as it stands, to put it back after a change."""
        return LinkState(
            kind=self.kind,
            external_id=self.external_id,
            fields=dict(self.fields),
            fetched_at=self.fetched_at,
            identifiers=self.identifiers,
            image=self.image,
            given=dict(self.given),
            own_mapping=dict(self.own_mapping),
            targets=dict(self.targets),
        )

    def take_back(self, item: ItemSnapshot, target: str) -> ItemChanges:
        """Return the changes that clear what this source gave the field `target`.

        A single value is cleared while it is the one the source gave, and so is a
        list that is exactly what it gave. Otherwise, a list loses only the entries
        the source gave, so the ones the person added stay. A name is never cleared.

        Raises:
            ValidationError: If `target` is the name.
            NothingToTakeBackError: If the field no longer holds what the source gave.
        """
        if target == "name":
            raise ValidationError("A name cannot be taken back. Change it instead.")
        if target not in self.gave(item):
            msg = "This field no longer holds what the source gave."
            raise NothingToTakeBackError(msg)
        current = item.current(target)
        whole = any(
            self.targets.get(source_field) == target and value_hash(current) == digest
            for source_field, digest in self.fields.items()
        )
        keys = set(self.given.get(target, ()))
        kept = (
            [e for e in current if entry_key(e) not in keys]
            if isinstance(current, list) and not whole
            else []
        )
        return _with_field(item, target, kept)

    def forget(self, target: str) -> None:
        """Forget that the source gave the field `target`, so a review sees it anew."""
        with self.changing():
            gone = {k for k, place in self.targets.items() if place == target}
            self.fields = {k: v for k, v in self.fields.items() if k not in gone}
            self.targets = {k: v for k, v in self.targets.items() if k not in gone}
            self.given = {k: v for k, v in self.given.items() if k != target}

    def restore(self, state: LinkState) -> None:
        """Put the link back as it stood before an apply."""
        self.kind = state.kind
        self.external_id = state.external_id
        self.fields = dict(state.fields)
        self.fetched_at = state.fetched_at
        self.identifiers = state.identifiers
        self.image = state.image
        self.given = dict(state.given)
        self.own_mapping = dict(state.own_mapping)
        self.targets = dict(state.targets)
        # What is kept is not history; it goes if it is of another record now.
        if not self._holds_this_record():
            self.kept = None
        self.touch()


def _with_field(item: ItemSnapshot, target: str, kept: list[Any]) -> ItemChanges:
    """The changes that leave the field `target` holding `kept`, or empty if none."""
    match target:
        case "description":
            return ItemChanges(name=None, description="", tags=None, attributes=None)
        case "tags":
            return ItemChanges(name=None, description=None, tags=kept, attributes=None)
        case _:
            attributes = {k: v for k, v in item.attributes.items() if k != target}
            if kept:
                attributes[target] = kept
            return ItemChanges(
                name=None, description=None, tags=None, attributes=attributes
            )
