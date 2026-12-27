"""A saved mapping's name and columns."""

import uuid

import pytest
import time_machine

from app.modules.transfer.domain.errors import InvalidSavedMappingError
from app.modules.transfer.domain.saved_mapping import MappingSettings, SavedMapping
from app.modules.transfer.domain.tabular import ColumnMapping

OWNER = uuid.UUID(int=0xA1)
SETTINGS = MappingSettings(mapping=(ColumnMapping(column="Title", target="name"),))


def _mapping(name: str = "Discogs export") -> SavedMapping:
    return SavedMapping.create(
        owner_id=OWNER, name=name, item_type="album", settings=SETTINGS
    )


def test_a_name_has_its_spaces_tidied() -> None:
    """Spaces at the ends go, and a run of them becomes one."""
    assert _mapping("  Discogs   export ").name == "Discogs export"


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
def test_a_name_has_to_be_one_to_a_hundred_characters(name: str) -> None:
    """Also when renamed."""
    with pytest.raises(InvalidSavedMappingError, match="1 to 100"):
        _mapping(name)
    with pytest.raises(InvalidSavedMappingError, match="1 to 100"):
        _mapping().rename(name)


def test_a_mapping_needs_a_column() -> None:
    """Also when its settings are replaced."""
    empty = MappingSettings(mapping=())
    with pytest.raises(InvalidSavedMappingError, match="at least one column"):
        SavedMapping.create(owner_id=OWNER, name="A", item_type="album", settings=empty)
    with pytest.raises(InvalidSavedMappingError, match="at least one column"):
        _mapping().replace_settings(empty)


def test_only_a_real_change_moves_updated_at() -> None:
    """The same name or settings again leave it alone."""
    with time_machine.travel("2026-12-27 09:00Z", tick=False):
        mapping = _mapping()
    with time_machine.travel("2026-12-27 10:00Z", tick=False):
        mapping.rename("Discogs export")
        mapping.replace_settings(SETTINGS)
        assert mapping.updated_at == mapping.created_at
        mapping.replace_settings(
            MappingSettings(mapping=SETTINGS.mapping, key_field="name")
        )
        assert mapping.updated_at > mapping.created_at
