"""An item's remembered match to an outside record."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import time_machine

from app.modules.enrichment.domain.combined_review import entry_key
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.errors import NothingToTakeBackError
from app.modules.enrichment.domain.provider import EnrichedRecord
from app.modules.enrichment.domain.review import FieldInfo, ItemSnapshot
from app.modules.enrichment.domain.undo import LinkState
from app.shared_kernel.errors import ValidationError
from app.shared_kernel.field_hash import value_hash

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


def _item(**over: object) -> ItemSnapshot:
    values: dict[str, object] = {
        "name": "Dune",
        "description": "From the source",
        "tags": ["sf", "mine"],
        "attributes": {"year": "1965", "authors": ["Herbert", "Mine"]},
        "version": datetime(2026, 12, 5, tzinfo=UTC),
        "fields": {
            "name": FieldInfo(kind=TargetKind.TEXT, label="Name"),
            "description": FieldInfo(kind=TargetKind.TEXT, label="Description"),
            "tags": FieldInfo(kind=TargetKind.TAGS, label="Tags"),
            "year": FieldInfo(kind=TargetKind.TEXT, label="Year"),
            "authors": FieldInfo(kind=TargetKind.ORDERED_LIST, label="Authors"),
        },
    }
    values.update(over)
    return ItemSnapshot(**values)  # type: ignore[arg-type]


def _gave() -> EnrichmentLink:
    """A link whose source gave the year, the description and some list entries."""
    link = _link(
        fields={
            "published": value_hash("1965"),
            "summary": value_hash("From the source"),
        }
    )
    link.attribute({"published": "year", "summary": "description"})
    link.remember({"authors": [entry_key("Herbert")], "tags": [entry_key("sf")]})
    return link


def test_taking_back_a_single_value_clears_it_and_leaves_the_rest() -> None:
    """The year goes; the other details stay."""
    changes = _gave().take_back(_item(), "year")

    assert changes.attributes == {"authors": ["Herbert", "Mine"]}
    assert (changes.name, changes.description, changes.tags) == (None, None, None)


def test_taking_back_a_description_empties_it() -> None:
    """An empty string, since the item update leaves a missing one unchanged."""
    changes = _gave().take_back(_item(), "description")

    assert (changes.description, changes.attributes, changes.tags) == ("", None, None)


def test_taking_back_a_list_removes_only_the_entries_the_source_gave() -> None:
    """What the person added stays."""
    link = _gave()

    assert link.take_back(_item(), "authors").attributes == {
        "year": "1965",
        "authors": ["Mine"],
    }
    assert link.take_back(_item(), "tags").tags == ["mine"]


def test_taking_back_a_list_that_is_all_the_sources_clears_it() -> None:
    """Nothing is left, so the field is cleared, not left empty."""
    link = _gave()
    item = _item(attributes={"year": "1965", "authors": ["Herbert"]})

    assert link.take_back(item, "authors").attributes == {"year": "1965"}


def test_a_list_that_is_exactly_what_the_source_gave_is_cleared_whole() -> None:
    """The whole list was applied, so the whole list goes."""
    link = _link(fields={"names": value_hash(["A", "B"])})
    link.attribute({"names": "authors"})
    item = _item(attributes={"authors": ["A", "B"]})

    assert link.take_back(item, "authors").attributes == {}


def test_a_value_the_person_changed_is_not_taken_back() -> None:
    """It is theirs now."""
    with pytest.raises(NothingToTakeBackError):
        _gave().take_back(_item(attributes={"year": "1966"}), "year")


def test_a_field_the_source_never_gave_is_not_taken_back() -> None:
    """Nothing to take."""
    with pytest.raises(NothingToTakeBackError):
        _gave().take_back(_item(), "tags_other")


def test_a_name_cannot_be_taken_back() -> None:
    """There is nothing to clear it to."""
    with pytest.raises(ValidationError, match="name"):
        _gave().take_back(_item(), "name")


def test_forgetting_a_field_drops_its_digest_target_and_given_entries() -> None:
    """The next review sees the field as new; the rest of the link stays."""
    link = _gave()

    link.forget("year")
    link.forget("authors")

    assert link.fields == {"summary": value_hash("From the source")}
    assert link.targets == {"summary": "description"}
    assert link.given == {"tags": [entry_key("sf")]}
    assert (link.external_id, link.provider) == ("OL1M", "open_library")


def test_a_link_gives_its_state_to_be_put_back() -> None:
    """The state is a copy, so changing the link afterwards leaves it as it was."""
    link = _gave()

    state = link.state()
    link.forget("year")

    assert isinstance(state, LinkState)
    assert "published" in state.fields
    link.restore(state)
    assert link.fields["published"] == value_hash("1965")


def _record(external_id: str = "OL1M", **overrides: object) -> EnrichedRecord:
    values: dict[str, object] = {
        "external_id": external_id,
        "kind": "book",
        "fields": {"title": "Dune", "pages": 412},
    }
    values.update(overrides)
    return EnrichedRecord(**values)  # type: ignore[arg-type]


def test_a_link_keeps_the_record_its_source_gave_with_when_it_was_read() -> None:
    """A record that says when it was read keeps that time; one that does not is now."""
    link = _link()
    read = datetime(2026, 12, 1, tzinfo=UTC)

    link.keep(_record(read_at=read))
    assert link.kept == _record(read_at=read)

    with time_machine.travel(datetime(2026, 12, 2, tzinfo=UTC), tick=False):
        link.keep(_record(fields={"title": "Dune Messiah"}))
    assert link.kept is not None
    assert link.kept.read_at == datetime(2026, 12, 2, tzinfo=UTC)
    assert link.kept.fields == {"title": "Dune Messiah"}


def test_a_link_keeps_only_its_own_record_and_only_a_newer_copy() -> None:
    """Another record, or one read before the one kept, changes nothing."""
    link = _link()
    newer = datetime(2026, 12, 5, tzinfo=UTC)
    link.keep(_record(read_at=newer))
    before = link.updated_at

    link.keep(_record("OL2M", read_at=datetime(2026, 12, 9, tzinfo=UTC)))
    link.keep(
        _record(fields={"title": "Old"}, read_at=datetime(2026, 12, 1, tzinfo=UTC))
    )
    link.keep(_record(read_at=newer))

    assert link.kept == _record(read_at=newer)
    assert link.updated_at == before


def test_a_kept_record_expires_after_the_source_s_limit_and_can_be_dropped() -> None:
    """With no limit, or nothing kept, it never expires."""
    link = _link()
    assert not link.kept_expired(timedelta(days=180))
    link.keep(_record(read_at=datetime(2026, 1, 1, tzinfo=UTC)))

    with time_machine.travel(datetime(2026, 6, 30, tzinfo=UTC), tick=False):
        assert not link.kept_expired(timedelta(days=180))
        assert not link.kept_expired(None)
    with time_machine.travel(datetime(2026, 7, 1, tzinfo=UTC), tick=False):
        assert link.kept_expired(timedelta(days=180))

    link.drop_kept()
    assert link.kept is None


def test_the_kept_record_is_not_part_of_the_link_s_history() -> None:
    """Undoing an apply leaves what the source last gave as it is."""
    link = _link()
    state = link.state()
    link.keep(_record(read_at=datetime(2026, 12, 1, tzinfo=UTC)))

    link.restore(state)

    assert link.kept == _record(read_at=datetime(2026, 12, 1, tzinfo=UTC))
    assert "kept" not in LinkState.__dataclass_fields__


def test_a_link_moved_to_another_record_keeps_that_one_whenever_it_was_read() -> None:
    """The old record's copy is replaced even by an older copy of the new one."""
    link = _link()
    link.keep(_record(read_at=datetime(2026, 12, 9, tzinfo=UTC)))

    link.relink("book", "OL2M", {})
    link.keep(_record("OL2M", read_at=datetime(2026, 12, 1, tzinfo=UTC)))

    assert link.kept == _record("OL2M", read_at=datetime(2026, 12, 1, tzinfo=UTC))


def test_undoing_a_move_to_another_record_forgets_that_record() -> None:
    """What is kept never speaks for a record the link no longer points at."""
    link = _link()
    state = link.state()
    link.relink("book", "OL2M", {})
    link.keep(_record("OL2M", read_at=datetime(2026, 12, 1, tzinfo=UTC)))

    link.restore(state)

    assert (link.external_id, link.kept) == ("OL1M", None)
