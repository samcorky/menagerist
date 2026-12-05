"""Remembering what was applied, and where a source's fields go."""

import uuid

import pytest

from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.type_source import TypeSource
from app.shared_kernel.errors import ValidationError

OWNER, ITEM, TYPE = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def _link(fields: dict[str, str] | None = None) -> EnrichmentLink:
    return EnrichmentLink.create(OWNER, ITEM, "films", "movie", "m1", fields or {})


def test_applying_from_the_same_record_adds_to_what_was_applied() -> None:
    """Fields applied earlier keep their digests; the ones applied now join them."""
    link = _link({"title": "h1", "year": "h2"})

    link.record_apply("movie", "m1", {"year": "h3", "plot": "h4"})

    assert link.fields == {"title": "h1", "year": "h3", "plot": "h4"}
    assert link.external_id == "m1"


def test_applying_from_another_record_starts_the_history_over() -> None:
    """Digests of another record say nothing about this one."""
    link = _link({"title": "h1"})

    link.record_apply("movie", "m2", {"year": "h3"})

    assert (link.external_id, link.fields) == ("m2", {"year": "h3"})


def test_applying_follows_a_record_the_source_has_renumbered() -> None:
    """A merged record answers with the surviving id, and the link follows it."""
    link = _link({"title": "h1"})

    link.record_apply("movie", "m9", {"year": "h3"}, previous_id="m1")

    assert link.external_id == "m9"
    assert link.fields == {"title": "h1", "year": "h3"}


def test_applying_notes_when_it_was_fetched() -> None:
    """The time moves on with each apply."""
    link = _link()
    before = link.fetched_at

    link.record_apply("movie", "m1", {"year": "h"})

    assert link.fetched_at >= before


def test_a_link_remembers_the_list_entries_its_source_gave() -> None:
    """Each once, joined to those given before, so a removed one stays removed."""
    link = _link()

    link.remember({"aka": ["b", "a"]})
    link.remember({"aka": ["a", "c"], "tags": []})

    assert link.given == {"aka": ["a", "b", "c"]}


def test_matching_another_record_keeps_what_was_given() -> None:
    """What the person removed from the item stays removed."""
    link = _link()
    link.remember({"aka": ["a"]})

    link.record_apply("movie", "m2", {})

    assert link.given == {"aka": ["a"]}


def _source(mapping: dict[str, str] | None = None) -> TypeSource:
    return TypeSource.create(OWNER, TYPE, "films", "movie", mapping or {})


def test_remembering_where_fields_go_adds_to_the_mapping() -> None:
    """What was chosen joins what was there; the same field is replaced."""
    source = _source({"year": "published", "plot": "description"})

    source.remap({"plot": "notes", "title": "name"})

    assert source.mapping == {
        "year": "published",
        "plot": "notes",
        "title": "name",
    }


def test_remembering_refuses_a_blank_name() -> None:
    """The same rules as choosing a mapping in the first place."""
    source = _source()

    with pytest.raises(ValidationError):
        source.remap({"title": " "})
    assert source.mapping == {}


def test_a_link_keeps_which_of_the_items_own_fields_take_what() -> None:
    """One sent elsewhere is forgotten; one not mentioned stays."""
    link = _link()
    link.place({"authors": "writer", "pages": "length"}, own={"writer", "length"})

    link.place({"authors": "name"}, own={"writer", "length"})

    assert link.own_mapping == {"pages": "length"}
