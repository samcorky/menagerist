"""One review across a type's sources: which agree, which differ, and what to write.

Each source's record is read as `build_rows` reads it for a review of its own, then the
values bound for one field are put side by side. Values are compared by meaning where
meaning is certain: text whatever its case, accents and spacing, dates by how much of
them is written, lists entry by entry. Anything else that is not equal differs; it is
never guessed to match.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.review import Basis, ItemSnapshot, build_rows
from app.shared_kernel.field_hash import value_hash
from app.shared_kernel.text import fold
from app.shared_kernel.three_way import FieldStatus, compare
from app.shared_kernel.value_conversion import MAX_ORDERED_ITEMS, MAX_TAGS

# The lists that take every source's entries, and how many each holds. An ordered
# list is one sequence, such as a track list, so it is taken whole from one source.
_LISTS = {
    TargetKind.TAGS: MAX_TAGS,
    TargetKind.MULTI_CHOICE: MAX_ORDERED_ITEMS,
}
_WORDS = frozenset({TargetKind.TEXT, TargetKind.LONGTEXT})
_TICKED = frozenset({FieldStatus.NEW, FieldStatus.SOURCE_CHANGED})


class Outcome(StrEnum):
    """How the sources stand against each other on one field."""

    ONLY = "only"
    AGREE = "agree"
    DIFFER = "differ"
    MERGED = "merged"


@dataclass(frozen=True, kw_only=True)
class SourceValues:
    """What one source says: its record, where its fields go and what was applied."""

    provider: str
    record: Mapping[str, object]
    mapping: Mapping[str, str]
    hashes: Mapping[str, str] = field(default_factory=dict)
    # What else the source's fields are called (`ProviderInfo.field_names`).
    names: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class Offer:
    """One source's value for a field, as it would be written."""

    provider: str
    source_field: str
    value: object


@dataclass(frozen=True, kw_only=True)
class CombinedRow:
    """One item field, what each source offers for it and what is proposed.

    `offers` are in the order the field takes its sources. `chosen_from` names those
    the proposed value comes from; for a `combined` list, one that takes every
    source's entries, those it gains an entry from.
    """

    target: str
    target_kind: TargetKind
    current: object | None
    outcome: Outcome
    offers: tuple[Offer, ...]
    proposed: object
    chosen_from: tuple[str, ...]
    status: FieldStatus
    ticked: bool
    combined: bool = False

    @property
    def default_pick(self) -> str | None:
        """The source whose value a review takes unless told otherwise.

        A list that is `combined` takes every source's entries, so names none.
        """
        if self.combined:
            return None
        return self.chosen_from[0] if self.chosen_from else self.offers[0].provider


@dataclass(frozen=True, kw_only=True)
class SourceField:
    """A source's field, where it goes if anywhere, and the fields that could take it.

    For a field that gives the item nothing yet, `target` is where a place still to
    be looked up will go. `basis` says why a placed one goes where it does.
    """

    provider: str
    source_field: str
    value: object
    options: tuple[str, ...]
    new_kinds: tuple[TargetKind, ...] = ()
    target: str | None = None
    basis: Basis | None = None


@dataclass(frozen=True, kw_only=True)
class CombinedReview:
    """The item's fields any source has something for, and each source's fields.

    `placed` are the source fields that give a row a value, and `unmapped` the rest.
    """

    rows: list[CombinedRow]
    unmapped: list[SourceField]
    placed: list[SourceField] = field(default_factory=list)


def _plain(value: object) -> object:
    """Text without its case, accents and extra spaces; anything else as it is."""
    return " ".join(fold(value).split()) if isinstance(value, str) else value


def entry_key(entry: object) -> str:
    """Return the digest a list entry is recognised by, however it is written."""
    return value_hash(_plain(entry))


def _completes(fuller: object, other: object) -> bool:
    """Whether the date `fuller` says all `other` does, and more."""
    return str(fuller).startswith(f"{other}-")


def same_value(kind: TargetKind, one: object, other: object) -> bool:
    """Whether two values for a field of `kind` mean the same."""
    if kind in _WORDS:
        return value_hash(_plain(one)) == value_hash(_plain(other))
    return value_hash(one) == value_hash(other)


def _entries(value: object) -> list[object]:
    return value if isinstance(value, list) else []


@dataclass(frozen=True, kw_only=True)
class _Bound:
    """An offer, with the digest of what its source's field last gave the item."""

    offer: Offer
    applied: str | None


def _merged(
    target: str,
    kind: TargetKind,
    current: object | None,
    bound: Sequence[_Bound],
    given: Collection[str],
) -> CombinedRow:
    """The person's entries, then each source's new ones.

    An entry a source gave before and the item no longer has was removed, and stays so.
    """
    proposed = list(_entries(current))
    seen = {entry_key(entry) for entry in proposed} | set(given)
    gained: list[str] = []
    for item in bound:
        for entry in _entries(item.offer.value):
            if (key := entry_key(entry)) not in seen and len(proposed) < _LISTS[kind]:
                seen.add(key)
                proposed.append(entry)
                gained.append(item.offer.provider)
    status = FieldStatus.NEW if gained else FieldStatus.SAME
    return CombinedRow(
        target=target,
        target_kind=kind,
        current=current,
        outcome=Outcome.MERGED if len(bound) > 1 else Outcome.ONLY,
        offers=tuple(item.offer for item in bound),
        proposed=proposed,
        chosen_from=tuple(dict.fromkeys(gained)),
        status=status,
        ticked=status in _TICKED,
        combined=True,
    )


def _choose(kind: TargetKind, offers: Sequence[Offer]) -> tuple[object, bool]:
    """The value to propose, and whether any offer disagrees with it.

    The first offer's value stands. Of dates, a later one that completes it replaces
    it, and a shorter one it completes agrees.
    """
    proposed = offers[0].value
    differs = False
    for offer in offers[1:]:
        if same_value(kind, proposed, offer.value):
            continue
        if kind is TargetKind.PARTIAL_DATE and _completes(offer.value, proposed):
            proposed = offer.value
        elif not (
            kind is TargetKind.PARTIAL_DATE and _completes(proposed, offer.value)
        ):
            differs = True
    return proposed, differs


def _status(
    kind: TargetKind, current: object | None, proposed: object, bound: Sequence[_Bound]
) -> FieldStatus:
    """How the proposed value stands against the item's.

    A value a source gave is that source's to change: while the source still gives it,
    the person's choice of it stands, whichever source is preferred.
    """
    supplier = next(b for b in bound if same_value(kind, b.offer.value, proposed))
    base = compare(current, supplier.applied, proposed)
    if base is FieldStatus.NEW:
        return base
    dates = kind is TargetKind.PARTIAL_DATE
    if same_value(kind, current, proposed) or (dates and _completes(current, proposed)):
        return FieldStatus.SAME
    held = value_hash(current)
    gave = [b for b in bound if b.applied == held]
    if not gave:
        return base
    if dates and _completes(proposed, current):
        return FieldStatus.SOURCE_CHANGED
    if all(same_value(kind, b.offer.value, current) for b in gave):
        return FieldStatus.ITEM_EDITED
    return FieldStatus.SOURCE_CHANGED


def _chosen(
    target: str, kind: TargetKind, current: object | None, bound: Sequence[_Bound]
) -> CombinedRow:
    """One value for a field that holds one."""
    offers = tuple(item.offer for item in bound)
    proposed, differs = _choose(kind, offers)
    if len(offers) == 1:
        outcome = Outcome.ONLY
    else:
        outcome = Outcome.DIFFER if differs else Outcome.AGREE
    status = _status(kind, current, proposed, bound)
    return CombinedRow(
        target=target,
        target_kind=kind,
        current=current,
        outcome=outcome,
        offers=offers,
        proposed=proposed,
        chosen_from=tuple(
            o.provider for o in offers if same_value(kind, o.value, proposed)
        ),
        status=status,
        ticked=status in _TICKED,
    )


def combine(
    sources: Sequence[SourceValues],
    item: ItemSnapshot,
    *,
    order: Mapping[str, Sequence[str]] | None = None,
    given: Mapping[str, Collection[str]] | None = None,
) -> CombinedReview:
    """Put what every source says about `item` into one review.

    `sources` are in the type's order, which `order` may change for a target by naming
    the providers to put first. `given` holds, for a list target, the `entry_key` of
    every entry a source has given the item before.
    """
    bound: dict[str, list[_Bound]] = {}
    unmapped: list[SourceField] = []
    placed_fields: list[SourceField] = []
    for source in sources:
        taken: set[str] = set()
        placed = build_rows(
            source.record, source.mapping, item, source.hashes, source.names
        )
        for row in placed:
            if row.target is None or row.converted is None or row.target in taken:
                # A field another of the source's fields already fills is not placed.
                unmapped.append(
                    SourceField(
                        provider=source.provider,
                        source_field=row.source_field,
                        value=row.value,
                        options=row.options,
                        new_kinds=row.new_kinds,
                        target=None if row.target in taken else row.target,
                    )
                )
            else:
                taken.add(row.target)
                placed_fields.append(
                    SourceField(
                        provider=source.provider,
                        source_field=row.source_field,
                        value=row.value,
                        options=row.options,
                        new_kinds=row.new_kinds,
                        target=row.target,
                        basis=row.basis,
                    )
                )
                offer = Offer(
                    provider=source.provider,
                    source_field=row.source_field,
                    value=row.converted,
                )
                bound.setdefault(row.target, []).append(
                    _Bound(offer=offer, applied=source.hashes.get(row.source_field))
                )
    rows: list[CombinedRow] = []
    for target, info in item.fields.items():
        if target not in bound:
            continue
        first = list((order or {}).get(target, ()))
        ranked = sorted(
            bound[target],
            key=lambda b: (
                first.index(b.offer.provider)
                if b.offer.provider in first
                else len(first)
            ),
        )
        current = item.current(target)
        if info.kind in _LISTS:
            entries = (given or {}).get(target, ())
            rows.append(_merged(target, info.kind, current, ranked, entries))
        else:
            rows.append(_chosen(target, info.kind, current, ranked))
    return CombinedReview(rows=rows, unmapped=unmapped, placed=placed_fields)
