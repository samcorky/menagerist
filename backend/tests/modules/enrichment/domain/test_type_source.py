"""A source an item type is enriched from."""

import uuid

import pytest

from app.modules.enrichment.domain.type_source import (
    MAX_MAPPING_ENTRIES,
    TypeSource,
    field_order,
)
from app.shared_kernel.errors import ValidationError

OWNER = uuid.uuid4()
TYPE = uuid.uuid4()


def _source(**overrides: object) -> TypeSource:
    values: dict[str, object] = {
        "owner_id": OWNER,
        "type_id": TYPE,
        "provider": "tmdb",
        "kind": "movie",
        "mapping": {"title": "name"},
    }
    values.update(overrides)
    return TypeSource.create(**values)  # type: ignore[arg-type]


def test_a_source_remembers_the_provider_kind_and_mapping() -> None:
    """What was chosen for the type is what is kept."""
    source = _source()

    assert (source.type_id, source.provider, source.kind) == (TYPE, "tmdb", "movie")
    assert source.mapping == {"title": "name"}


def test_a_source_keeps_its_own_copy_of_the_mapping() -> None:
    """Changing the caller's dict later does not change the source."""
    mapping = {"title": "name"}
    source = _source(mapping=mapping)
    mapping["year"] = "released"

    assert source.mapping == {"title": "name"}


def test_the_mapping_may_be_empty() -> None:
    """The person maps fields later, in the review."""
    assert _source(mapping={}).mapping == {}


@pytest.mark.parametrize("field", ["provider", "kind"])
@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_provider_or_kind_is_refused(field: str, blank: str) -> None:
    """A source must name where and what to search."""
    with pytest.raises(ValidationError):
        _source(**{field: blank})


@pytest.mark.parametrize(
    "mapping", [{"": "name"}, {"title": ""}, {"title": " "}, {" ": "name"}]
)
def test_a_mapping_entry_needs_both_names(mapping: dict[str, str]) -> None:
    """An entry with a blank side maps nothing."""
    with pytest.raises(ValidationError):
        _source(mapping=mapping)


def test_a_mapping_is_limited_in_size() -> None:
    """A type does not need more entries than a provider has fields."""
    too_many = {f"field{n}": f"key{n}" for n in range(MAX_MAPPING_ENTRIES + 1)}

    with pytest.raises(ValidationError):
        _source(mapping=too_many)


def _ranked(provider: str, position: int, **rank: int) -> TypeSource:
    return _source(provider=provider, position=position, field_rank=rank)


def test_a_source_keeps_the_fields_it_is_ranked_for() -> None:
    """The ranks chosen are the ranks kept, as their own copy."""
    rank = {"born": 0}
    source = _source(field_rank=rank)
    rank["died"] = 1

    assert source.field_rank == {"born": 0}


@pytest.mark.parametrize("bad", [{" ": 0}, {"born": -1}])
def test_a_rank_needs_a_field_and_a_place_from_zero(bad: dict[str, int]) -> None:
    """A blank field or a negative place is refused."""
    with pytest.raises(ValidationError):
        _source(field_rank=bad)


def test_a_source_is_ranked_for_a_limited_number_of_fields() -> None:
    """The same limit as a mapping."""
    with pytest.raises(ValidationError):
        _source(field_rank={f"f{n}": 0 for n in range(MAX_MAPPING_ENTRIES + 1)})


def test_a_ranked_source_comes_first_for_its_field_only() -> None:
    """The type's order stands for every field nobody ranks."""
    sources = [
        _ranked("wiki", 0),
        _ranked("tmdb", 1, born=0),
        _ranked("books", 2),
    ]

    assert field_order(sources) == {"born": ["tmdb", "wiki", "books"]}


def test_several_ranked_sources_go_by_their_places_then_the_rest() -> None:
    """Places order those that name the field; the others follow the type's order."""
    sources = [
        _ranked("wiki", 0),
        _ranked("tmdb", 1, born=1),
        _ranked("books", 2, born=0),
        _ranked("films", 3),
    ]

    assert field_order(sources) == {"born": ["books", "tmdb", "wiki", "films"]}


def test_sources_that_rank_nothing_leave_the_order_to_the_type() -> None:
    """No field is named, so there is nothing to say."""
    assert field_order([_ranked("wiki", 0), _ranked("tmdb", 1)]) == {}
