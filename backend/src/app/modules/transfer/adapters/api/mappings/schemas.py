"""Bodies and responses for column mappings kept by name."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.transfer.adapters.api.items.schemas import (
    ColumnMappingEntry,
    ConnectionColumnEntry,
    ExtraFieldEntry,
)
from app.modules.transfer.application.mapping_fit import Fit, MappingFit
from app.modules.transfer.application.saved_mappings import (
    CreateSavedMappingCommand,
    UpdateSavedMappingCommand,
)
from app.modules.transfer.domain.bundle import NameLookup
from app.modules.transfer.domain.saved_mapping import (
    MAX_NAME_LENGTH,
    MappingSettings,
    SavedMapping,
)
from app.modules.transfer.domain.tabular import ConnectionEnd, DayMonthOrder
from app.platform.request_model import RequestModel

_SETTINGS_EXAMPLE: dict[str, Any] = {
    "mapping": [
        {"column": "Title", "target": "name", "extra": None},
        {"column": "Cat. No.", "target": "catalogue", "extra": None},
        {"column": "Notes", "target": None, "extra": None},
    ],
    "connections": [],
    "list_separator": ",",
    "day_month_order": "day_first",
    "key_field": "catalogue",
}
_MAPPING_EXAMPLE: dict[str, Any] = {
    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e40",
    "name": "Discogs export",
    "item_type": "album",
    "settings": _SETTINGS_EXAMPLE,
    "created_at": "2026-12-27T09:00:00Z",
    "updated_at": "2026-12-27T09:00:00Z",
}


class MappingSettingsEntry(RequestModel):
    """Where each column goes, and how the file is read and recognised."""

    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"examples": [_SETTINGS_EXAMPLE]}
    )

    mapping: list[ColumnMappingEntry] = Field(
        description="Where each column goes, by the column's name in the header row.",
        min_length=1,
        max_length=1000,
    )
    connections: list[ConnectionColumnEntry] = Field(
        default_factory=list,
        description="Columns that connect each row to another item, found by its "
        + "name; at most 5.",
        max_length=5,
    )
    list_separator: str = Field(
        default=",",
        description="What separates several choices or tags in one cell.",
        max_length=5,
    )
    day_month_order: DayMonthOrder = Field(
        default=DayMonthOrder.DAY_FIRST,
        description="Which number of a date written as `03/04/2019` is the day.",
    )
    key_field: str | None = Field(
        default=None,
        description="The field or kept detail that recognises rows imported before.",
        max_length=200,
    )

    def to_domain(self) -> MappingSettings:
        """The settings the mapping keeps."""
        return MappingSettings(
            mapping=tuple(m.to_domain() for m in self.mapping),
            connections=tuple(c.to_domain() for c in self.connections),
            list_separator=self.list_separator,
            day_month_order=self.day_month_order,
            key_field=self.key_field,
        )


class MappedColumnResponse(BaseModel):
    """Where one column goes."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"column": "Title", "target": "name", "extra": None}]
        }
    )

    column: str = Field(description="The column's name in the header row.")
    target: str | None = Field(
        default=None,
        description="`name`, `description`, `tags`, a field's key, or null to ignore "
        + "the column.",
    )
    extra: ExtraFieldEntry | None = Field(
        default=None,
        description="The column is kept as each item's own field instead.",
    )


class ConnectedColumnResponse(BaseModel):
    """A column naming another item each row connects to."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "column": "Label",
                    "relationship_type": "released_by",
                    "item_type": "label",
                    "row_end": "source",
                    "on_missing": "create",
                }
            ]
        }
    )

    column: str = Field(description="The column's name in the header row.")
    relationship_type: str = Field(description="The connection type's slug.")
    item_type: str = Field(description="The slug of the other item's type.")
    row_end: ConnectionEnd = Field(description="Which end the row's own item is.")
    on_missing: NameLookup = Field(
        description="With no item of that name: `create` one, or `skip` it."
    )


class MappingSettingsResponse(BaseModel):
    """What a saved mapping keeps."""

    model_config = ConfigDict(json_schema_extra={"examples": [_SETTINGS_EXAMPLE]})

    mapping: list[MappedColumnResponse] = Field(description="Where each column goes.")
    connections: list[ConnectedColumnResponse] = Field(
        description="Columns that connect each row to another item."
    )
    list_separator: str = Field(
        description="What separates several choices or tags in one cell."
    )
    day_month_order: DayMonthOrder = Field(
        description="Which number of a date written as `03/04/2019` is the day."
    )
    key_field: str | None = Field(
        description="The field or kept detail that recognises rows imported before."
    )

    @classmethod
    def from_domain(cls, settings: MappingSettings) -> MappingSettingsResponse:
        """The settings as the API shows them."""
        return cls(
            mapping=[
                MappedColumnResponse(
                    column=m.column,
                    target=m.target,
                    extra=None
                    if m.extra is None
                    else ExtraFieldEntry(
                        key=m.extra.key, title=m.extra.title, kind=m.extra.kind
                    ),
                )
                for m in settings.mapping
            ],
            connections=[
                ConnectedColumnResponse(
                    column=c.column,
                    relationship_type=c.relationship_type,
                    item_type=c.item_type,
                    row_end=c.row_end,
                    on_missing=c.on_missing,
                )
                for c in settings.connections
            ],
            list_separator=settings.list_separator,
            day_month_order=settings.day_month_order,
            key_field=settings.key_field,
        )


class CreateSavedMappingRequest(RequestModel):
    """Request body for keeping a mapping by name."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "name": "Discogs export",
                    "item_type": "album",
                    "settings": _SETTINGS_EXAMPLE,
                }
            ]
        },
    )

    name: str = Field(
        description="Its name, unique among your mappings for the item type, "
        + "ignoring case.",
        max_length=MAX_NAME_LENGTH,
    )
    item_type: str = Field(
        description="The slug of the item type its rows become.", max_length=200
    )
    settings: MappingSettingsEntry = Field(description="What it keeps.")

    def to_command(self) -> CreateSavedMappingCommand:
        """Convert this request into a `CreateSavedMappingCommand`."""
        return CreateSavedMappingCommand(
            name=self.name, item_type=self.item_type, settings=self.settings.to_domain()
        )


class UpdateSavedMappingRequest(RequestModel):
    """Request body for changing a mapping. Omitted fields are left as they are."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [{"name": "Discogs CSV"}, {"settings": _SETTINGS_EXAMPLE}]
        },
    )

    name: str | None = Field(
        default=None, description="Its new name.", max_length=MAX_NAME_LENGTH
    )
    settings: MappingSettingsEntry | None = Field(
        default=None, description="Replaces everything it kept."
    )

    def to_command(self, mapping_id: uuid.UUID) -> UpdateSavedMappingCommand:
        """Convert this request into an `UpdateSavedMappingCommand`."""
        return UpdateSavedMappingCommand(
            mapping_id=mapping_id,
            name=self.name,
            settings=None if self.settings is None else self.settings.to_domain(),
        )


class SavedMappingResponse(BaseModel):
    """A column mapping kept by name, as returned by the API."""

    model_config = ConfigDict(json_schema_extra={"examples": [_MAPPING_EXAMPLE]})

    id: uuid.UUID = Field(description="The mapping's id.")
    name: str = Field(description="Its name.")
    item_type: str = Field(description="The slug of the item type its rows become.")
    settings: MappingSettingsResponse = Field(description="What it keeps.")
    created_at: datetime = Field(description="When it was saved.")
    updated_at: datetime = Field(description="When it last changed.")

    @classmethod
    def from_domain(cls, mapping: SavedMapping) -> SavedMappingResponse:
        """Build a response from a domain `SavedMapping`."""
        return cls(
            id=mapping.id,
            name=mapping.name,
            item_type=mapping.item_type,
            settings=MappingSettingsResponse.from_domain(mapping.settings),
            created_at=mapping.created_at,
            updated_at=mapping.updated_at,
        )


class MappingFitResponse(BaseModel):
    """A saved mapping an uploaded file can use, and what of it it cannot."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "mapping": _MAPPING_EXAMPLE,
                    "fit": "partial",
                    "missing_columns": ["Cat. No."],
                    "gone_fields": ["venue"],
                    "gone_details": [],
                    "gone_connections": [],
                    "key_missing": True,
                }
            ]
        }
    )

    mapping: SavedMappingResponse = Field(description="The saved mapping.")
    fit: Fit = Field(
        description="`full`: the file has every column it names, the item type every "
        + "field it fills, and its key can be read. `partial`: the file has some of "
        + "its columns."
    )
    missing_columns: list[str] = Field(
        description="The columns it names that the file does not have."
    )
    gone_fields: list[str] = Field(
        description="The keys of fields it fills that the item type no longer has."
    )
    gone_details: list[str] = Field(
        description="The titles of columns it keeps as an item's own detail that are "
        + "now fields of the item type, so cannot be kept so."
    )
    gone_connections: list[str] = Field(
        description="The connection types it uses that you no longer have, or whose "
        + "other item type you no longer have."
    )
    key_missing: bool = Field(
        description="Its key column cannot be read, so the key has to be chosen again."
    )

    @classmethod
    def from_domain(cls, found: MappingFit) -> MappingFitResponse:
        """Build a response from a domain `MappingFit`."""
        return cls(
            mapping=SavedMappingResponse.from_domain(found.mapping),
            fit=found.fit,
            missing_columns=list(found.missing_columns),
            gone_fields=list(found.gone_fields),
            gone_details=list(found.gone_details),
            gone_connections=list(found.gone_connections),
            key_missing=found.key_missing,
        )
