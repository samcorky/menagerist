"""Bodies and responses for files uploaded once and imported by id."""

from dataclasses import asdict
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.entrypoints.api.shared.progress_schemas import (
    SNAPSHOT_EXAMPLE,
    ProgressSnapshotResponse,
)
from app.modules.transfer.adapters.api.items.schemas import (
    ColumnMappingEntry,
    ConnectionColumnEntry,
    ItemImportResultResponse,
    RefusedFileResponse,
)
from app.modules.transfer.domain.item_import import (
    ImportKind,
    ImportOptions,
    ImportStatus,
    KeptBecause,
    KeptKind,
)
from app.modules.transfer.domain.tabular import DayMonthOrder
from app.platform.request_model import RequestModel

if TYPE_CHECKING:
    from app.modules.transfer.application.stored_imports import ItemImportView

KEPT_EXAMPLE: dict[str, Any] = {
    "kind": "item",
    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
    "label": "Signed photo of Ada Lovelace",
    "reason": "edited",
}
UNDO_EXAMPLE: dict[str, Any] = {
    "items_removed": 118,
    "items_reverted": 0,
    "items_restored": 0,
    "connections_removed": 40,
    "files_removed": 96,
    "types_removed": 0,
    "collections_removed": 0,
    "kept_count": 1,
    "kept": [KEPT_EXAMPLE],
}
ITEM_IMPORT_EXAMPLE: dict[str, Any] = {
    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e40",
    "filename": "autographs.csv",
    "size": 48213,
    "kind": "csv",
    "status": "running",
    "ahead": None,
    "progress": SNAPSHOT_EXAMPLE,
    "result": None,
    "failure": None,
    "can_undo": False,
    "undo": None,
    "undo_failure": None,
    "undone_at": None,
    "created_at": "2026-11-24T12:00:00Z",
    "queued_at": "2026-11-24T12:01:10Z",
    "started_at": "2026-11-24T12:01:12Z",
    "finished_at": None,
    "expires_at": "2026-11-25T12:00:00Z",
}


class InspectImportFileBody(RequestModel):
    """The item type to read an uploaded file against."""

    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"examples": [{"item_type": "autograph"}]}
    )

    item_type: str = Field(description="The slug of the item type the rows become.")


class ImportOptionsBody(RequestModel):
    """How to import an uploaded file: its item type and where each column goes."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "item_type": "autograph",
                    "mapping": [
                        {"column": "title", "target": "name"},
                        {"column": "signed_on", "target": "signed_on"},
                    ],
                    "key_field": "name",
                }
            ]
        },
    )

    item_type: str = Field(description="The slug of the item type the rows become.")
    mapping: list[ColumnMappingEntry] = Field(
        description="Where each column goes: a `target`, or `extra` to keep the "
        + "column as each item's own field."
    )
    list_separator: str = Field(
        default=",", description="What separates several choices or tags in one cell."
    )
    day_month_order: DayMonthOrder = Field(
        default=DayMonthOrder.DAY_FIRST,
        description="Which number of a date written as `03/04/2019` is the day.",
    )
    key_field: str | None = Field(
        default=None,
        description="The field or kept detail that recognises rows imported before. "
        + "Without it, every row is imported.",
    )
    restore: list[str] = Field(
        default_factory=list,
        description="Keys of rows and connections deleted after an earlier import "
        + "that are to be created again.",
    )
    connections: list[ConnectionColumnEntry] = Field(
        default_factory=list,
        description="Columns that connect each row to another item, found by its "
        + "name; at most 5.",
    )
    whole_source: bool = Field(
        default=False,
        description="Whether the file is everything the source has. Items imported "
        + "earlier that it no longer holds are then listed as `missing`; they are "
        + "kept unless their keys are in `delete_missing`. Needs `key_field`.",
    )
    delete_missing: list[str] = Field(
        default_factory=list,
        description="Keys of items listed as `missing` that are to be deleted. They "
        + "move to Recently deleted. Keys not listed as missing are ignored, and "
        + "none is honoured without `whole_source`.",
        max_length=10_000,
    )
    leave_out: list[Annotated[str, StringConstraints(max_length=50)]] = Field(
        default_factory=list,
        description="Refs of rows not to create, such as `row-12`, for example ones "
        + "that share a name with an item you have (`namesake_name`). A row "
        + "recognised by its key is not affected.",
        max_length=10_000,
    )

    def to_domain(self) -> ImportOptions:
        """The options the import reads."""
        return ImportOptions(
            item_type=self.item_type,
            mapping=tuple(m.to_domain() for m in self.mapping),
            list_separator=self.list_separator,
            day_month_order=self.day_month_order,
            key_field=self.key_field,
            restore=tuple(self.restore),
            connections=tuple(c.to_domain() for c in self.connections),
            whole_source=self.whole_source,
            delete_missing=tuple(self.delete_missing),
            leave_out=tuple(self.leave_out),
        )


class KeptEntryResponse(BaseModel):
    """Something undoing an import left in place, and why."""

    model_config = ConfigDict(json_schema_extra={"examples": [KEPT_EXAMPLE]})

    kind: KeptKind = Field(description="What kind of thing it is.")
    id: UUID = Field(description="Its id.")
    label: str = Field(description="Its name; both ends' names for a connection.")
    reason: KeptBecause = Field(
        description="`edited`: it has changed since. `in_use`: it has a connection, "
        + "file or collection of its own, or items use it. `needed`: a type that "
        + "things in Recently deleted need, to be restored. `not_allowed`: it could "
        + "not be put back."
    )


class ImportUndoResponse(BaseModel):
    """What undoing an import took back, and what it left."""

    model_config = ConfigDict(json_schema_extra={"examples": [UNDO_EXAMPLE]})

    items_removed: int = Field(
        description="Items the import added that are not there any more."
    )
    items_reverted: int = Field(
        description="Items it changed that have old values back."
    )
    items_restored: int = Field(description="Items it deleted that are back.")
    connections_removed: int = Field(description="Connections it added, now removed.")
    files_removed: int = Field(description="Pictures and files it added, now removed.")
    types_removed: int = Field(
        description="Item types and connection types it made, now removed."
    )
    collections_removed: int = Field(description="Collections it made, now removed.")
    kept_count: int = Field(description="How many things were left in place.")
    kept: list[KeptEntryResponse] = Field(
        description="The first 50 things left in place, with the reason."
    )


class ItemImportResponse(BaseModel):
    """An uploaded file and what has become of its import."""

    model_config = ConfigDict(json_schema_extra={"examples": [ITEM_IMPORT_EXAMPLE]})

    id: UUID = Field(description="The uploaded file's id.")
    filename: str = Field(description="The file's name as uploaded.")
    size: int = Field(description="The file's size in bytes.")
    kind: ImportKind = Field(
        description="`csv` for a spreadsheet, `csv_zip` for one zipped with its "
        + "pictures, `bundle` for a file Menagerist exported."
    )
    status: ImportStatus = Field(
        description="`uploaded` until it is imported, then `queued`, `running`, and "
        + "`succeeded` or `failed`. Undoing it goes through `undo_queued` and "
        + "`undoing` to `undone`, or back to how it ended if the undo fails."
    )
    ahead: int | None = Field(
        default=None,
        description="While `queued` or `undo_queued`, how many will run before it; "
        + "otherwise null.",
    )
    progress: ProgressSnapshotResponse | None = Field(
        default=None,
        description="How far the import, or its undo, has got, once it has started.",
    )
    result: ItemImportResultResponse | None = Field(
        default=None, description="What the import added, once it has succeeded."
    )
    failure: str | None = Field(
        default=None, description="Why the import failed, if it did."
    )
    can_undo: bool = Field(
        default=False,
        description="Whether the import can be undone: it has ended, did something, "
        + "and is not undone already.",
    )
    undo: ImportUndoResponse | None = Field(
        default=None, description="What undoing it took back, once `undone`."
    )
    undo_failure: str | None = Field(
        default=None, description="Why the last undo failed, if it did."
    )
    undone_at: datetime | None = Field(
        default=None, description="When it was undone, if it was."
    )
    created_at: datetime = Field(description="When the file was uploaded.")
    queued_at: datetime | None = Field(
        default=None, description="When the import, or its undo, was asked for."
    )
    started_at: datetime | None = Field(
        default=None, description="When the import, or its undo, started."
    )
    finished_at: datetime | None = Field(
        default=None, description="When the import ended."
    )
    expires_at: datetime = Field(
        description="When the file and this record are removed, if not before."
    )

    @classmethod
    def from_domain(cls, view: ItemImportView) -> ItemImportResponse:
        """Build from an import and its place in the queue."""
        item = view.item
        outcome = item.outcome
        return cls(
            id=item.id,
            filename=item.filename,
            size=item.size,
            kind=item.kind,
            status=item.status,
            ahead=view.ahead,
            progress=(
                None
                if item.progress is None
                else ProgressSnapshotResponse.model_validate(item.progress)
            ),
            result=(
                None
                if outcome is None
                else ItemImportResultResponse(
                    items_added=outcome.items_added,
                    items_updated=outcome.items_updated,
                    items_deleted=outcome.items_deleted,
                    connections_added=outcome.connections_added,
                    files_added=outcome.files_added,
                    files_refused=outcome.files_refused,
                    refused=[
                        RefusedFileResponse(filename=f.filename, reason=f.reason)
                        for f in outcome.refused
                    ],
                )
            ),
            failure=item.failure,
            can_undo=item.can_undo,
            undo=None if item.undo is None else ImportUndoResponse(**asdict(item.undo)),
            undo_failure=item.undo_failure,
            undone_at=item.undone_at,
            created_at=item.created_at,
            queued_at=item.queued_at,
            started_at=item.started_at,
            finished_at=item.finished_at,
            expires_at=item.expires_at,
        )
