"""What puts an item back after an apply."""

import json
import uuid
from datetime import UTC, datetime

from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.review import FieldInfo, ItemChanges, ItemSnapshot
from app.modules.enrichment.domain.undo import LinkState, UndoRecord, build_undo

VERSION = datetime(2026, 11, 30, 12, 0, 1, 500000, tzinfo=UTC)
OWNER, ITEM = uuid.uuid4(), uuid.uuid4()


def _item(**overrides: object) -> ItemSnapshot:
    values: dict[str, object] = {
        "name": "Matrix",
        "description": None,
        "tags": ["film"],
        "attributes": {"year": "1998", "rating": 5},
        "version": VERSION,
        "fields": {"name": FieldInfo(kind=TargetKind.TEXT, label="Name")},
    }
    values.update(overrides)
    return ItemSnapshot(**values)  # type: ignore[arg-type]


def test_undoing_puts_back_only_what_the_apply_changed() -> None:
    """A field the apply left alone is left alone."""
    changes = ItemChanges(
        name="The Matrix", description=None, tags=None, attributes=None
    )

    undo = build_undo(_item(), changes)

    assert undo == ItemChanges(
        name="Matrix", description=None, tags=None, attributes=None
    )


def test_undoing_restores_tags_and_details_as_they_were_whole() -> None:
    """The lists and details come back exactly, not by taking away what was added."""
    changes = ItemChanges(
        name=None,
        description=None,
        tags=["film", "sci-fi"],
        attributes={"year": "1999", "rating": 5},
    )

    undo = build_undo(_item(), changes)

    assert undo.tags == ["film"]
    assert undo.attributes == {"year": "1998", "rating": 5}


def test_a_description_that_was_empty_is_put_back_as_empty() -> None:
    """The update cannot unset a description, so nothing is the empty string."""
    changes = ItemChanges(name=None, description="Sand.", tags=None, attributes=None)

    assert build_undo(_item(description=None), changes).description == ""
    assert build_undo(_item(description="Old"), changes).description == "Old"


def test_an_undo_record_survives_being_stored_as_json() -> None:
    """What goes into the short-lived store comes back the same."""
    record = UndoRecord(
        owner_id=OWNER,
        item_id=ITEM,
        provider="films",
        version=VERSION,
        changes=ItemChanges(
            name="Matrix", description="", tags=["film"], attributes={"year": "1998"}
        ),
        link=LinkState(
            kind="movie",
            external_id="m1",
            fields={"title": "h"},
            fetched_at=datetime(2026, 11, 1, 9, 30, tzinfo=UTC),
            identifiers=("imdb:tt0133093",),
        ),
    )

    again = UndoRecord.from_json(json.loads(json.dumps(record.to_json())))

    assert again == record


def test_an_undo_record_stored_before_identifiers_reads_back_with_none() -> None:
    """A record kept in the store from before still undoes."""
    record = UndoRecord(
        owner_id=OWNER,
        item_id=ITEM,
        provider="films",
        version=VERSION,
        changes=ItemChanges(name="M", description=None, tags=None, attributes=None),
        link=LinkState(
            kind="movie",
            external_id="m1",
            fields={},
            fetched_at=datetime(2026, 11, 1, 9, 30, tzinfo=UTC),
        ),
    )
    stored = record.to_json()
    link = stored["link"]
    assert isinstance(link, dict)
    del link["identifiers"]

    again = UndoRecord.from_json(json.loads(json.dumps(stored)))

    assert again.link is not None
    assert again.link.identifiers == ()


def test_an_undo_record_for_a_link_the_apply_created_has_no_link_state() -> None:
    """Undoing then removes the link."""
    record = UndoRecord(
        owner_id=OWNER,
        item_id=ITEM,
        provider="films",
        version=VERSION,
        changes=ItemChanges(
            name="Matrix", description=None, tags=None, attributes=None
        ),
        link=None,
    )

    assert UndoRecord.from_json(json.loads(json.dumps(record.to_json()))).link is None


def test_a_link_can_be_set_back_to_what_it_was() -> None:
    """Its record, digests and fetch time all return."""
    link = EnrichmentLink.create(OWNER, ITEM, "films", "movie", "m1", {"title": "h1"})
    state = LinkState(
        kind="movie",
        external_id="m1",
        fields={"title": "h1"},
        fetched_at=link.fetched_at,
    )
    link.record_apply("movie", "m2", {"year": "h2"})

    link.restore(state)

    assert (link.kind, link.external_id, link.fields) == (
        "movie",
        "m1",
        {"title": "h1"},
    )
    assert link.fetched_at == state.fetched_at
