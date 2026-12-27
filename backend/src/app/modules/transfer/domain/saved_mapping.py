"""A way of reading a kind of CSV that a person kept by name, to use again."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from app.modules.transfer.domain.errors import InvalidSavedMappingError
from app.modules.transfer.domain.tabular import (
    ColumnMapping,
    ConnectionColumn,
    DayMonthOrder,
)
from app.shared_kernel.mixins import Identifiable, Timestamped

MAX_NAME_LENGTH = 100


@dataclass(frozen=True, kw_only=True)
class MappingSettings:
    """Where each column goes, and how the file is read and recognised.

    These are what stay the same from one export of a source to the next. What is
    chosen for one file only, such as rows to leave out, is not kept.
    """

    mapping: tuple[ColumnMapping, ...]
    connections: tuple[ConnectionColumn, ...] = ()
    list_separator: str = ","
    day_month_order: DayMonthOrder = DayMonthOrder.DAY_FIRST
    key_field: str | None = None


def _clean_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not 1 <= len(cleaned) <= MAX_NAME_LENGTH:
        raise InvalidSavedMappingError(
            f"A mapping's name must be 1 to {MAX_NAME_LENGTH} characters."
        )
    return cleaned


def _checked(settings: MappingSettings) -> MappingSettings:
    if not settings.mapping:
        raise InvalidSavedMappingError("A mapping needs at least one column.")
    return settings


@dataclass(kw_only=True, eq=False)
class SavedMapping(Identifiable, Timestamped):
    """A person's mapping for files of one item type, kept under a name.

    The name is unique among the person's mappings for that type, ignoring case.
    """

    owner_id: uuid.UUID
    name: str
    item_type: str
    settings: MappingSettings

    @classmethod
    def create(
        cls,
        *,
        owner_id: uuid.UUID,
        name: str,
        item_type: str,
        settings: MappingSettings,
    ) -> SavedMapping:
        """Create a mapping with a new id and timestamps.

        Raises:
            InvalidSavedMappingError: If the name, with its spaces tidied, is not 1
                to 100 characters, or no column is given.
        """
        now = datetime.now(UTC)
        return cls(
            id=uuid.uuid7(),
            owner_id=owner_id,
            name=_clean_name(name),
            item_type=item_type,
            settings=_checked(settings),
            created_at=now,
            updated_at=now,
        )

    def rename(self, name: str) -> None:
        """Change the name.

        Raises:
            InvalidSavedMappingError: If the tidied name is not 1 to 100 characters.
        """
        with self.changing():
            self.name = _clean_name(name)

    def replace_settings(self, settings: MappingSettings) -> None:
        """Keep these settings in place of the old ones.

        Raises:
            InvalidSavedMappingError: If no column is given.
        """
        with self.changing():
            self.settings = _checked(settings)
