"""A source an item type is enriched from."""

import uuid

import pytest

from app.modules.enrichment.domain.type_source import MAX_MAPPING_ENTRIES, TypeSource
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
