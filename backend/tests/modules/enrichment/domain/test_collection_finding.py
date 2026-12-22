"""A finding is a gap in what a person has of a hub's works."""

import uuid
from datetime import UTC, datetime

import pytest

from app.modules.enrichment.domain.collection_finding import (
    MAX_MISSING,
    MIN_OWNED,
    CollectionFinding,
    CollectionFindingKind,
    MissingRecord,
    is_gap,
)

OWNER = uuid.UUID(int=0xA1)
NOW = datetime(2026, 12, 22, 12, tzinfo=UTC)


def _finding(**over: object) -> CollectionFinding:
    values: dict[str, object] = {
        "provider": "tmdb",
        "hub_kind": "collection",
        "hub_id": "c1",
        "hub_title": "The Matrix Collection",
        "group_label": "Films",
        "work_kind": "movie",
        "have": 2,
        "total": 4,
        "at_least": False,
        "missing": (MissingRecord(external_id="m3", title="Revolutions"),),
        "owned_item_ids": (),
    }
    return CollectionFinding.create(OWNER, **{**values, **over})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("owned", "listed", "expected"),
    [
        (0, 5, False),
        (MIN_OWNED - 1, 5, False),
        (MIN_OWNED, 5, True),
        (4, 5, True),
        (5, 5, False),
    ],
)
def test_a_gap_needs_several_owned_and_some_missing(
    owned: int, listed: int, *, expected: bool
) -> None:
    """One is no pattern, and all is no gap."""
    assert is_gap(owned=owned, listed=listed) is expected


def test_a_new_finding_is_a_gap_owned_by_the_person_and_not_dismissed() -> None:
    """It starts out visible."""
    finding = _finding()
    assert (finding.kind, finding.owner_id, finding.is_dismissed) == (
        CollectionFindingKind.GAP,
        OWNER,
        False,
    )
    assert finding.key == ("tmdb", "collection", "c1", "movie")


def test_it_keeps_no_more_missing_records_than_it_may() -> None:
    """A long list is cut, so a finding stays small."""
    many = tuple(
        MissingRecord(external_id=str(n), title=str(n)) for n in range(MAX_MISSING + 5)
    )
    assert len(_finding(missing=many).missing) == MAX_MISSING


def test_refreshing_takes_the_new_counts_and_leaves_a_dismissal_alone() -> None:
    """A later scan updates what was found, not what the person decided."""
    finding = _finding()
    finding.dismiss(NOW)
    item = uuid.uuid4()

    finding.refresh(
        hub_title="Matrix",
        have=3,
        total=4,
        at_least=True,
        missing=tuple(
            MissingRecord(external_id=str(n), title=str(n))
            for n in range(MAX_MISSING + 1)
        ),
        owned_item_ids=(item,),
    )

    assert (finding.hub_title, finding.have, finding.total, finding.at_least) == (
        "Matrix",
        3,
        4,
        True,
    )
    assert len(finding.missing) == MAX_MISSING
    assert finding.owned_item_ids == (item,)
    assert finding.dismissed_at == NOW


def test_a_connection_finding_names_its_item_and_keeps_it_when_refreshed() -> None:
    """The item the people appear in is kept, and a refresh may name another."""
    film, other = uuid.uuid4(), uuid.uuid4()
    finding = _finding(kind=CollectionFindingKind.CONNECTION, item_id=film)
    assert (finding.kind, finding.item_id) == (CollectionFindingKind.CONNECTION, film)

    finding.refresh(
        hub_title="Matrix",
        have=1,
        total=2,
        at_least=False,
        missing=(),
        owned_item_ids=(),
    )
    assert finding.item_id == film

    finding.refresh(
        hub_title="Matrix",
        have=1,
        total=2,
        at_least=False,
        missing=(),
        owned_item_ids=(),
        item_id=other,
    )
    assert finding.item_id == other


def test_a_finding_can_be_dismissed_and_restored() -> None:
    """Setting aside is reversible."""
    finding = _finding()
    finding.dismiss(NOW)
    assert finding.is_dismissed is True
    finding.restore()
    assert (finding.is_dismissed, finding.dismissed_at) == (False, None)
