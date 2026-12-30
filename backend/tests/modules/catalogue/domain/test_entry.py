import pytest

from app.modules.catalogue.domain.entry import CatalogueEntry, EntrySection
from app.modules.catalogue.domain.errors import InvalidEntryError
from app.modules.transfer.domain.bundle import (
    BundleCollection,
    BundleItemType,
    BundlePreset,
)

_PRESET = BundlePreset(ref="preset-1", kind="choice_list", label="L", definition={})
_TYPE = BundleItemType(ref="person", slug="person", label="Person")


def _entry(**kwargs: object) -> CatalogueEntry:
    return CatalogueEntry(
        id="x",
        title="X",
        description="d",
        section=EntrySection.FIELD,
        **kwargs,  # type: ignore[arg-type]
    )


def test_an_entry_needs_something_to_install() -> None:
    """An entry needs something to install."""
    with pytest.raises(InvalidEntryError):
        _entry()


def test_an_entry_cannot_mix_presets_with_types() -> None:
    """An entry cannot mix presets with types."""
    with pytest.raises(InvalidEntryError):
        _entry(presets=(_PRESET,), item_types=(_TYPE,))


def test_a_preset_entry_and_a_type_entry_are_valid() -> None:
    """A preset entry and a type entry are valid."""
    assert _entry(presets=(_PRESET,)).presets == (_PRESET,)
    assert _entry(item_types=(_TYPE,)).item_types == (_TYPE,)


def test_a_smart_collection_needs_a_rule() -> None:
    """A collection in an entry is a smart one, so it needs a rule."""
    manual = BundleCollection(ref="collection-1", name="Mine")
    with pytest.raises(InvalidEntryError, match="needs a rule"):
        _entry(item_types=(_TYPE,), collections=(manual,))


def test_a_collection_rule_must_be_portable() -> None:
    """A rule naming one particular collection cannot be shipped."""
    rule = {
        "kind": "collection",
        "collection_id": "0193f0e0-0000-7000-8000-000000000000",
    }
    collection = BundleCollection(ref="collection-1", name="Mine", definition=rule)
    with pytest.raises(InvalidEntryError, match="collection 'Mine'"):
        _entry(item_types=(_TYPE,), collections=(collection,))


def test_collections_need_types() -> None:
    """Collections only come with an entry that installs types."""
    rule = {"kind": "item_type", "slug": "person"}
    collection = BundleCollection(ref="collection-1", name="People", definition=rule)
    with pytest.raises(InvalidEntryError, match="no types"):
        _entry(presets=(_PRESET,), collections=(collection,))
