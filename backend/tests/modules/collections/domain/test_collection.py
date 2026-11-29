import dataclasses
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from app.modules.collections.domain.collection import (
    Collection,
    CollectionKind,
    Membership,
    Visibility,
)
from app.modules.collections.domain.errors import (
    CollectionKindError,
    CollectionNotFoundError,
    InvalidCollectionError,
)
from app.shared_kernel.errors import ConflictError, NotFoundError, ValidationError
from app.shared_kernel.slug import Slug


def _make(name: str = "My vinyl", slug: str = "my-vinyl") -> Collection:
    """Build a collection with fixed inputs."""
    return Collection.create(name=name, slug=Slug(slug), owner_id=uuid.uuid7())


def test_create_sets_identity_timestamps_and_defaults() -> None:
    """A new collection is a live, manual, private shelf with a uuid7 id."""
    owner = uuid.uuid7()
    before = datetime.now(UTC)
    c = Collection.create(
        name="My vinyl", slug=Slug("my-vinyl"), owner_id=owner, description="LPs"
    )
    assert c.id.version == 7
    assert before <= c.created_at <= datetime.now(UTC)
    assert c.updated_at == c.created_at
    assert c.kind is CollectionKind.MANUAL
    assert c.visibility is Visibility.PRIVATE
    assert c.owner_id == owner
    assert c.description == "LPs"
    assert c.deleted_at is None
    assert not c.is_deleted


def test_create_description_defaults_to_none() -> None:
    """Description is optional."""
    assert _make().description is None


def test_create_trims_name() -> None:
    """Surrounding whitespace is removed from the name."""
    assert _make(name="  Funkos \n").name == "Funkos"


@pytest.mark.parametrize("name", ["", "   ", "\t\n", "x" * 121, " " + "x" * 121])
def test_create_rejects_bad_names(name: str) -> None:
    """Empty, blank and over-long names are invalid."""
    with pytest.raises(InvalidCollectionError):
        _make(name=name)


def test_create_accepts_120_characters() -> None:
    """The length limit is inclusive."""
    assert len(_make(name="x" * 120).name) == 120


def test_explicit_slug_is_normalised_by_slug() -> None:
    """The Slug value object normalises an explicit slug."""
    assert _make(slug="To Watch!").slug.value == "to-watch"


def test_rename_changes_name_and_touches_updated_at() -> None:
    """Renaming trims the name and bumps updated_at only."""
    c = _make()
    created = c.created_at
    c.rename("  Records ")
    assert c.name == "Records"
    assert c.updated_at >= created
    assert c.created_at == created


def test_rename_leaves_slug_alone() -> None:
    """The slug is immutable across renames."""
    c = _make()
    c.rename("Something else")
    assert c.slug.value == "my-vinyl"


@pytest.mark.parametrize("name", ["", "  ", "x" * 121])
def test_rename_validates_and_keeps_old_name(name: str) -> None:
    """A bad rename raises and changes nothing."""
    c = _make()
    with pytest.raises(InvalidCollectionError):
        c.rename(name)
    assert c.name == "My vinyl"


def test_soft_delete_marks_deleted() -> None:
    """Soft delete comes from the mixin."""
    c = _make()
    c.soft_delete()
    assert c.is_deleted
    assert c.deleted_at == c.updated_at


def test_membership_is_frozen() -> None:
    """A membership cannot be changed after creation."""
    m = Membership(
        collection_id=uuid.uuid7(), item_id=uuid.uuid7(), added_at=datetime.now(UTC)
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        m.added_at = datetime.now(UTC)  # type: ignore[misc]


def test_errors_map_to_shared_kernel_bases() -> None:
    """Validation and not-found errors use the bases that map to 422 and 404."""
    assert issubclass(InvalidCollectionError, ValidationError)
    assert issubclass(CollectionNotFoundError, NotFoundError)


_DEFINITION = {"op": "and", "conditions": [{"field": "name", "value": {"a": [1, 2]}}]}


def test_create_without_definition_is_manual() -> None:
    """No definition means a manual collection."""
    c = _make()
    assert c.kind is CollectionKind.MANUAL
    assert c.definition is None


def test_create_with_definition_is_dynamic() -> None:
    """A definition makes the collection dynamic and is stored as given."""
    c = Collection.create(
        name="Smart", slug=Slug("smart"), owner_id=uuid.uuid7(), definition=_DEFINITION
    )
    assert c.kind is CollectionKind.DYNAMIC
    assert c.definition == _DEFINITION


def test_create_with_empty_definition_is_dynamic() -> None:
    """An empty definition is still a definition."""
    c = Collection.create(
        name="Smart", slug=Slug("smart"), owner_id=uuid.uuid7(), definition={}
    )
    assert c.kind is CollectionKind.DYNAMIC


def test_replace_definition_on_dynamic_touches_updated_at() -> None:
    """Replacing a dynamic collection's definition stores it and bumps updated_at."""
    c = Collection.create(
        name="Smart", slug=Slug("smart"), owner_id=uuid.uuid7(), definition={}
    )
    c.updated_at = datetime(2000, 1, 1, tzinfo=UTC)
    c.replace_definition(_DEFINITION)
    assert c.definition == _DEFINITION
    assert c.updated_at > datetime(2000, 1, 1, tzinfo=UTC)
    assert c.kind is CollectionKind.DYNAMIC


def test_replace_definition_on_manual_raises() -> None:
    """A manual collection never gains a definition."""
    c = _make()
    with pytest.raises(CollectionKindError):
        c.replace_definition(_DEFINITION)
    assert c.definition is None


def test_ensure_manual_membership() -> None:
    """Only manual collections accept membership changes."""
    _make().ensure_manual_membership()
    smart = Collection.create(
        name="Smart", slug=Slug("smart"), owner_id=uuid.uuid7(), definition={}
    )
    with pytest.raises(CollectionKindError):
        smart.ensure_manual_membership()


def test_kind_error_is_a_conflict() -> None:
    """The kind error maps to a 409 through the conflict base type."""
    assert issubclass(CollectionKindError, ConflictError)


def test_rename_slug_changes_slug_and_touches() -> None:
    """The slug is replaced and updated_at moves; the name is untouched."""
    c = _make()
    c.updated_at = datetime(2000, 1, 1, tzinfo=UTC)

    c.rename_slug(Slug("new-link"))

    assert c.slug.value == "new-link"
    assert c.name == "My vinyl"
    assert c.updated_at > datetime(2000, 1, 1, tzinfo=UTC)


def test_a_new_collection_has_the_automatic_summary() -> None:
    """No summary means the totals are chosen automatically."""
    assert _make().summary is None


def test_a_summary_total_may_be_split_by_type_or_tag() -> None:
    """A kept total carries `by`, and only type or tag are accepted."""
    shelf = _make()

    shelf.replace_summary([{"fn": "count", "by": "tag"}, {"fn": "count", "by": "type"}])
    assert shelf.summary == [
        {"fn": "count", "by": "tag"},
        {"fn": "count", "by": "type"},
    ]

    with pytest.raises(InvalidCollectionError, match="`by` is one of"):
        shelf.replace_summary([{"fn": "count", "by": "field"}])


def test_replace_summary_sets_it_and_none_goes_back_to_automatic() -> None:
    """A list is the person's own choice, even an empty one; None resets it."""
    shelf = _make()
    before = shelf.updated_at

    shelf.replace_summary([{"fn": "sum", "type": "film", "key": "price"}])
    assert shelf.summary == [{"fn": "sum", "type": "film", "key": "price"}]
    assert shelf.updated_at >= before

    shelf.replace_summary([])
    assert shelf.summary == []

    shelf.replace_summary(None)
    assert shelf.summary is None


@pytest.mark.parametrize(
    "summary",
    [
        [{"fn": "count"}] * 11,
        ["sum"],
        [{"type": "film"}],
        [{"fn": "count", "colour": "red"}],
        [{"fn": 3}],
        [{"fn": ""}],
        [{"fn": "x" * 201}],
        [{"fn": "a\x00b"}],
    ],
)
def test_replace_summary_refuses_what_is_not_a_short_list_of_totals(
    summary: list[Any],
) -> None:
    """A summary is up to ten flat objects of short text."""
    with pytest.raises(InvalidCollectionError):
        _make().replace_summary(summary)
