"""An item's remembered match to an outside record."""

import uuid
from datetime import UTC, datetime

from app.modules.enrichment.domain.combined_review import entry_key
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot

OWNER = uuid.uuid4()
ITEM = uuid.uuid4()


def _link(**overrides: object) -> EnrichmentLink:
    values: dict[str, object] = {
        "owner_id": OWNER,
        "item_id": ITEM,
        "provider": "open_library",
        "kind": "book",
        "external_id": "OL1M",
        "fields": {"title": "h1"},
    }
    values.update(overrides)
    return EnrichmentLink.create(**values)  # type: ignore[arg-type]


def test_a_new_link_remembers_the_match_and_when_it_was_fetched() -> None:
    """The record, the item and the hashes as first applied."""
    link = _link()

    assert (link.provider, link.kind, link.external_id) == (
        "open_library",
        "book",
        "OL1M",
    )
    assert link.item_id == ITEM
    assert link.fields == {"title": "h1"}
    assert link.fetched_at == link.created_at


def test_a_link_keeps_its_own_copy_of_the_hashes() -> None:
    """Changing the caller's dict later does not change the link."""
    hashes = {"title": "h1"}
    link = _link(fields=hashes)
    hashes["title"] = "changed"

    assert link.fields == {"title": "h1"}


def test_a_refetch_updates_the_id_the_source_resolved_to_and_the_hashes() -> None:
    """A merged record's surviving id replaces the old one."""
    link = _link()
    before = link.updated_at

    link.record_fetch("OL2M", {"title": "h2", "pages": "h3"})

    assert link.external_id == "OL2M"
    assert link.fields == {"title": "h2", "pages": "h3"}
    assert link.fetched_at >= before
    assert link.updated_at >= before


def test_choosing_a_different_match_replaces_the_record() -> None:
    """The person picks another record: new id, new kind, new hashes."""
    link = _link()

    link.relink("movie", "tt1", {"title": "h9"})

    assert (link.kind, link.external_id, link.fields) == (
        "movie",
        "tt1",
        {"title": "h9"},
    )


def test_a_link_knows_its_records_identifiers_each_once_in_order() -> None:
    """They are what lets the same thing at another source be recognised."""
    link = _link()
    assert not link.identifiers
    before = link.updated_at

    link.know(["isbn:9780441172719", "imdb:tt0087182", "isbn:9780441172719"])

    assert link.identifiers == ("imdb:tt0087182", "isbn:9780441172719")
    assert link.updated_at >= before


def test_restoring_a_link_puts_its_identifiers_back() -> None:
    """An undone apply to another record takes that record's identifiers away."""
    from app.modules.enrichment.domain.undo import LinkState

    link = _link()
    state = LinkState(
        kind="book",
        external_id="OL1M",
        fields={},
        fetched_at=link.fetched_at,
        identifiers=("isbn:9780441172719",),
    )
    link.know(["imdb:tt0087182"])

    link.restore(state)

    assert link.identifiers == ("isbn:9780441172719",)


def test_values_are_applied_when_the_link_holds_their_digests() -> None:
    """The fetch that wrote them says when."""
    link = _link()

    assert link.applied_at == link.fetched_at


def test_a_match_with_nothing_applied_has_no_applied_time() -> None:
    """Linking alone writes no values into the item."""
    assert _link(fields={}).applied_at is None


def test_a_list_with_none_of_its_entries_left_is_no_longer_the_sources() -> None:
    """Every entry the source gave has been removed."""
    link = _link()
    link.remember({"tags": [entry_key("theirs")]})
    item = ItemSnapshot(
        name="Dune",
        description=None,
        tags=["mine"],
        attributes={},
        version=datetime(2026, 12, 5, tzinfo=UTC),
        fields={"tags": FieldInfo(kind=TargetKind.TAGS, label="Tags")},
    )

    assert link.gave(item) == []


def test_a_link_keeps_the_picture_its_record_offered() -> None:
    """It is what a card shows when the item has no cover of its own."""
    link = _link()
    assert link.image is None
    before = link.updated_at

    link.see_picture("poster.jpg")

    assert link.image == "poster.jpg"
    assert link.updated_at >= before


def test_a_record_without_a_picture_takes_the_remembered_one_away() -> None:
    """A source that no longer has a picture is not shown as having one."""
    link = _link()
    link.see_picture("poster.jpg")

    link.see_picture(None)

    assert link.image is None


def test_restoring_a_link_puts_its_picture_back() -> None:
    """An undone apply to another record takes that record's picture away."""
    from app.modules.enrichment.domain.undo import LinkState

    link = _link()
    state = LinkState(
        kind="movie",
        external_id="tt1",
        fields={},
        fetched_at=link.fetched_at,
        image="poster.jpg",
    )
    link.see_picture("other.jpg")

    link.restore(state)

    assert link.image == "poster.jpg"
