"""What each source gave, once a person's choices from a combined review are known."""

from collections.abc import Mapping, Sequence  # noqa: TC003
from dataclasses import dataclass, field

from app.modules.enrichment.domain.combined_review import (
    CombinedRow,
    Offer,
    entry_key,
    same_value,
)
from app.shared_kernel.field_hash import value_hash
from app.shared_kernel.three_way import is_empty


@dataclass(kw_only=True)
class Contribution:
    """What one source gave the item.

    `hashes` are the digests of its fields that were written, `mapping` where those
    went, and `given`, by list field, the digest of each of its entries the item has.
    A value the item already held that the source states the same also counts, so it
    shows as given by that source too.
    """

    hashes: dict[str, str] = field(default_factory=dict)
    mapping: dict[str, str] = field(default_factory=dict)
    given: dict[str, list[str]] = field(default_factory=dict)


def _held_entries(offer: Offer, value: object) -> list[str]:
    """The digests of the offered entries that `value`, a list, holds."""
    if not isinstance(offer.value, list) or not isinstance(value, list):
        return []
    held = {entry_key(entry) for entry in value}
    return [key for entry in offer.value if (key := entry_key(entry)) in held]


def contributions(
    rows: Sequence[CombinedRow], written: Mapping[str, object]
) -> dict[str, Contribution]:
    """Return what each source gave, by source; one that gave nothing is left out.

    A source gave a field when its value is the one written, or for a list, when an
    entry of its own is in it. Its digest is of its own value, so a review of that
    source alone reads it rightly. List entries the item already had count as given
    too, so removing one later keeps it removed. A field left alone that holds what a
    source offers is one that source agrees with, and it is recorded as given by it,
    so a source found later shows the values it matches.
    """
    gave: dict[str, Contribution] = {}
    for row in rows:
        value = written.get(row.target, row.current)
        for offer in row.offers:
            entries = _held_entries(offer, value)
            agrees = (
                row.target not in written
                and not is_empty(value)
                and same_value(row.target_kind, offer.value, value)
            )
            took = agrees or (
                row.target in written
                and (bool(entries) or same_value(row.target_kind, offer.value, value))
            )
            if not took and not entries:
                continue
            found = gave.setdefault(offer.provider, Contribution())
            if entries:
                found.given[row.target] = entries
            if took:
                found.hashes[offer.source_field] = value_hash(offer.value)
                found.mapping[offer.source_field] = row.target
    return gave
