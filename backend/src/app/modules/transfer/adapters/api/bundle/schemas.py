import uuid  # noqa: TC003 - the request body is read at runtime
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.transfer.adapters.api.plan_schemas import (
    PlanBlockerResponse,
    PlannedEntityResponse,
    blockers_from_domain,
    entities_from_domain,
)
from app.modules.transfer.application.bundle_files import ExportBundleQuery
from app.modules.transfer.domain.bundle import BUNDLE_FORMAT
from app.modules.transfer.domain.entity_kind import EntityKind
from app.modules.transfer.domain.tabular import MAX_LISTED_PROBLEMS
from app.platform.request_model import RequestModel

if TYPE_CHECKING:
    from app.modules.transfer.application.bundle_archives import StoredBundlePlan
    from app.modules.transfer.application.bundle_export import (
        ArchivePlan,
        ExportContents,
    )
    from app.modules.transfer.application.bundle_files import CollectionExportOptions
    from app.modules.transfer.application.pipeline import AppliedBundle
    from app.modules.transfer.domain.plan import Plan
    from app.modules.transfer.domain.table_files import PictureReport

BUNDLE_EXAMPLE: dict[str, Any] = {
    "format": "menagerist-bundle",
    "version": 3,
    "presets": [
        {
            "ref": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e30",
            "kind": "choice_list",
            "label": "Condition grades",
            "description": None,
            "definition": {"options": ["Mint", "Near Mint", "Good"]},
        }
    ],
    "relationship_types": [
        {
            "ref": "01978c3e-9a40-7c11-b3d2-5e7a0f4c8d62",
            "slug": "wrote",
            "label": "Wrote",
            "reverse_label": "Written by",
            "description": None,
            "directional": True,
            "holder": "none",
            "source_types": [],
            "target_types": [],
            "attributes_schema": None,
            "parent": None,
        }
    ],
    "item_types": [
        {
            "ref": "01978c3e-7d1f-7a4e-8b55-0c6f1d2e9a41",
            "slug": "record",
            "label": "Record",
            "description": None,
            "attributes_schema": {
                "type": "object",
                "properties": {
                    "condition": {
                        "type": "string",
                        "title": "Condition",
                        "x-menagerist": {
                            "kind": "choice",
                            "list": {"$preset": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e30"},
                        },
                    }
                },
            },
            "icon": None,
            "colour": None,
            "parent": None,
            "settings": None,
        }
    ],
    "items": [
        {
            "ref": "01978c3e-b1c2-7e08-a9d4-6f3b2c1d0e57",
            "type_ref": "01978c3e-7d1f-7a4e-8b55-0c6f1d2e9a41",
            "name": "Kind of Blue",
            "description": None,
            "attributes": {"condition": "Near Mint"},
            "tags": ["jazz"],
            "extra_schema": None,
        },
        {
            "ref": "01978c3e-d4e5-7f19-8c3a-7a4b5c6d7e80",
            "type_ref": "01978c3e-7d1f-7a4e-8b55-0c6f1d2e9a41",
            "name": "A Love Supreme",
            "description": None,
            "attributes": {},
            "tags": [],
            "extra_schema": None,
        },
    ],
    "connections": [
        {
            "source_ref": "01978c3e-d4e5-7f19-8c3a-7a4b5c6d7e80",
            "target_ref": "01978c3e-b1c2-7e08-a9d4-6f3b2c1d0e57",
            "type_ref": "01978c3e-9a40-7c11-b3d2-5e7a0f4c8d62",
            "attributes": {},
        }
    ],
    "collections": [
        {
            "ref": "01978c3e-f6a7-7b2c-9d4e-8b5c6d7e8f91",
            "name": "Jazz shelf",
            "description": None,
            "item_refs": ["01978c3e-b1c2-7e08-a9d4-6f3b2c1d0e57"],
            "definition": None,
        }
    ],
}


class BundlePresetEntry(BaseModel):
    """One saved list, field or field group in a `menagerist-bundle` file."""

    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"examples": [BUNDLE_EXAMPLE["presets"][0]]}
    )

    ref: str = Field(description="Its id within the file; an export uses the id.")
    kind: str = Field(description="`field`, `field_set`, `choice_list` or `unit_list`.")
    label: str = Field(description="Its name.")
    description: str | None = Field(default=None, description="What it is for.")
    definition: dict[str, Any] = Field(description="Its definition, by kind.")


_SCHEMA_DESCRIPTION = (
    "Its fields. A field that uses a saved list names it as "
    + '`{"$preset": ref}`, where `ref` is a preset in the same file.'
)


class BundleItemTypeEntry(BaseModel):
    """One item type in a `menagerist-bundle` file of version 2."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [BUNDLE_EXAMPLE["item_types"][0]]},
    )

    ref: str = Field(description="Its id within the file; an export uses the id.")
    slug: str = Field(description="Its short name, as used in URLs.")
    label: str = Field(description="Its name.")
    description: str | None = Field(default=None, description="What it is for.")
    attributes_schema: dict[str, Any] | None = Field(
        default=None,
        description=_SCHEMA_DESCRIPTION,
    )
    icon: str | None = Field(default=None, description="Its icon name.")
    colour: str | None = Field(default=None, description="Its colour name.")
    parent: str | None = Field(
        default=None,
        description=(
            "The `ref` of the item type this is a subtype of, which is in the same "
            + "file and is not itself a subtype; null for a top-level type."
        ),
    )
    settings: dict[str, Any] | None = Field(
        default=None,
        description=(
            "Its own choices about how it looks and behaves, as an item type's "
            + "`settings` are; null for none."
        ),
    )


class BundleRelationshipTypeEntry(BaseModel):
    """One connection type in a `menagerist-bundle` file of version 2."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [BUNDLE_EXAMPLE["relationship_types"][0]]},
    )

    ref: str = Field(description="Its id within the file; an export uses the id.")
    slug: str = Field(description="Its short name, as used in URLs.")
    label: str = Field(description="Its name.")
    reverse_label: str | None = Field(
        default=None, description="Its name read from the other end."
    )
    description: str | None = Field(default=None, description="What it is for.")
    directional: bool = Field(
        default=True, description="Whether it reads one way, not both."
    )
    holder: Literal["source", "target", "none"] = Field(
        default="none",
        description="Which end holds the other: `source`, `target` or `none`.",
    )
    source_types: list[str] = Field(
        default_factory=list,
        description="Item types allowed at the source end; empty allows any.",
    )
    target_types: list[str] = Field(
        default_factory=list,
        description="Item types allowed at the target end; empty allows any.",
    )
    attributes_schema: dict[str, Any] | None = Field(
        default=None, description="Its fields, as an item type's are."
    )
    parent: str | None = Field(
        default=None,
        description="The `ref` of its parent connection type, in this file.",
    )


class BundleRelationshipTypeExport(BundleRelationshipTypeEntry):
    """A connection type as exported: every field is written, the limits included."""

    holder: Literal["source", "target", "none"] = Field(
        description="Which end holds the other: `source`, `target` or `none`."
    )
    source_types: list[str] = Field(
        description="Item types allowed at the source end; empty allows any."
    )
    target_types: list[str] = Field(
        description="Item types allowed at the target end; empty allows any."
    )


class BundleItemEntry(BaseModel):
    """One item in a `menagerist-bundle` file of version 3."""

    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"examples": [BUNDLE_EXAMPLE["items"][0]]}
    )

    ref: str = Field(description="Its id within the file; an export uses the id.")
    type_ref: str | None = Field(
        default=None,
        description="The `ref` of its item type in the same file; none for no type.",
    )
    name: str = Field(description="Its name.")
    description: str | None = Field(default=None, description="Its notes.")
    attributes: dict[str, Any] = Field(
        default_factory=dict, description="Its field values, by field key."
    )
    tags: list[str] = Field(default_factory=list, description="Its tags.")
    extra_schema: dict[str, Any] | None = Field(
        default=None, description="Fields only this item has."
    )


class BundleConnectionEntry(BaseModel):
    """One connection between two items in a `menagerist-bundle` file."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [BUNDLE_EXAMPLE["connections"][0]]},
    )

    source_ref: str = Field(description="The `ref` of the item it starts from.")
    target_ref: str = Field(description="The `ref` of the item it points to.")
    type_ref: str = Field(description="The `ref` of its connection type.")
    attributes: dict[str, Any] = Field(
        default_factory=dict, description="Its field values, by field key."
    )
    again: bool = Field(
        default=False,
        description="One more between two items the file already joins by the same "
        + "connection type, such as a second purchase from the same seller.",
    )


class BundleCollectionEntry(BaseModel):
    """One collection in a `menagerist-bundle` file of version 3.

    It has either `item_refs` (a manual collection) or a `definition` (a smart one).
    """

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [BUNDLE_EXAMPLE["collections"][0]]},
    )

    ref: str = Field(description="Its id within the file; an export uses the id.")
    name: str = Field(description="Its name.")
    description: str | None = Field(default=None, description="What it is for.")
    item_refs: list[str] = Field(
        default_factory=list, description="The `ref`s of the items in a manual one."
    )
    definition: dict[str, Any] | None = Field(
        default=None, description="The rule of a smart collection."
    )
    summary: list[dict[str, Any]] | None = Field(
        default=None,
        max_length=10,
        description=(
            "The totals shown on it, as measures for `POST /nodes/aggregate`; "
            + "absent for the automatic ones."
        ),
    )


class BundleFile(RequestModel):
    """A bundle file to import. `format` says which reader takes it.

    A `menagerist-bundle` file has `version` 1 and the presets it holds,
    `version` 2, which can also hold connection types and item types, or
    `version` 3, which can also hold items, connections and collections.
    """

    model_config = ConfigDict(json_schema_extra={"examples": [BUNDLE_EXAMPLE]})

    format: str = Field(
        description="The file format, such as `menagerist-bundle`.",
        examples=["menagerist-bundle"],
    )
    version: int = Field(description="The version of that format.", examples=[1])
    exported_at: str | None = Field(
        default=None,
        description="When the file was made, as an ISO 8601 time; only ever shown.",
        examples=["2026-12-23T09:30:00+00:00"],
    )
    app_version: str | None = Field(
        default=None,
        description="The Menagerist version that made the file; only ever shown.",
        examples=["0.2026.12.0"],
    )
    presets: list[BundlePresetEntry] = Field(
        default_factory=list, description="The saved lists, fields and groups."
    )
    relationship_types: list[BundleRelationshipTypeEntry] = Field(
        default_factory=list,
        description="The connection types; from version 2.",
    )
    item_types: list[BundleItemTypeEntry] = Field(
        default_factory=list,
        description="The item types, with their saved lists in `presets`; version 2.",
    )
    items: list[BundleItemEntry] = Field(
        default_factory=list, description="The items; from version 3."
    )
    connections: list[BundleConnectionEntry] = Field(
        default_factory=list, description="The connections between items; version 3."
    )
    collections: list[BundleCollectionEntry] = Field(
        default_factory=list, description="The collections; from version 3."
    )

    def data(self) -> dict[str, Any]:
        """Return the file as the codec reads it."""
        return self.model_dump(exclude_unset=True)


class ExportBundleBody(RequestModel):
    """What to write to a file: choose at least one kind. Nothing limits how many."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"item_ids": ["01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e30"]}]
        }
    )

    preset_ids: list[uuid.UUID] = Field(
        default_factory=list, description="The saved lists, fields or groups."
    )
    item_type_ids: list[uuid.UUID] = Field(
        default_factory=list,
        description="The item types, with the saved lists they use.",
    )
    relationship_type_ids: list[uuid.UUID] = Field(
        default_factory=list, description="The connection types."
    )
    item_ids: list[uuid.UUID] = Field(
        default_factory=list,
        description="The items, with their types, the saved lists those use, and "
        + "the connections that join two of the items.",
    )
    item_query: dict[str, Any] | None = Field(
        default=None,
        description="Every item a search finds, as `POST /nodes/search` takes it "
        + '(`{"v": 1, "where": ..., "sort": [...]}`), however many; they come with '
        + "what `item_ids` bring.",
    )
    collection_ids: list[uuid.UUID] = Field(
        default_factory=list,
        description="The collections. A manual one brings its items; a smart one "
        + "keeps its conditions, which must be ones a file can carry.",
    )
    snapshot_collection_ids: list[uuid.UUID] = Field(
        default_factory=list,
        description="Collections written as what they hold now: a smart one becomes "
        + "a list of its current items, so its conditions need not travel. A "
        + "collection is in this list or in `collection_ids`, not both.",
    )
    format: str = Field(
        default=BUNDLE_FORMAT,
        description="The file format to write.",
        examples=[BUNDLE_FORMAT],
    )

    def to_query(self) -> ExportBundleQuery:
        """What the export is asked for."""
        return ExportBundleQuery(
            preset_ids=self.preset_ids,
            item_type_ids=self.item_type_ids,
            relationship_type_ids=self.relationship_type_ids,
            item_ids=self.item_ids,
            item_query=self.item_query,
            collection_ids=self.collection_ids,
            snapshot_collection_ids=self.snapshot_collection_ids,
            format=self.format,
        )


class ExportArchiveBody(ExportBundleBody):
    """What to write to a zip with its pictures and files."""

    remove_location: bool = Field(
        default=True,
        description="Whether photos are written without where they were taken. Only "
        + "the copies in the zip change.",
    )


class ExportContentsResponse(BaseModel):
    """How many of each kind of thing an export's file holds."""

    items: int = Field(description="Items.")
    connections: int = Field(description="Connections between those items.")
    item_types: int = Field(description="Item types.")
    connection_types: int = Field(description="Connection types.")
    saved_fields: int = Field(description="Saved fields and saved lists.")
    collections: int = Field(description="Collections.")

    @classmethod
    def from_domain(cls, contents: ExportContents) -> ExportContentsResponse:
        """Build from what the export counted."""
        return cls(
            items=contents.items,
            connections=contents.connections,
            item_types=contents.item_types,
            connection_types=contents.connection_types,
            saved_fields=contents.saved_fields,
            collections=contents.collections,
        )


class ExportArchivePlanResponse(BaseModel):
    """What an export's file would hold, and the pictures and files it would take."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "contents": {
                        "items": 120,
                        "connections": 34,
                        "item_types": 2,
                        "connection_types": 1,
                        "saved_fields": 3,
                        "collections": 0,
                    },
                    "files": 214,
                    "files_size": 398458880,
                    "rounds_places": False,
                    "problem": None,
                }
            ]
        }
    )

    contents: ExportContentsResponse = Field(
        description="What the file holds: what was chosen, and what comes with it."
    )
    files: int = Field(description="How many pictures and files there are.")
    files_size: int = Field(description="Their size together, in bytes.")
    rounds_places: bool = Field(
        description="Whether a location field's precision makes places in the file "
        + "less exact than your own items'."
    )
    problem: str | None = Field(
        default=None,
        description="Why they cannot go in one zip, or null when they can.",
    )

    @classmethod
    def from_domain(cls, plan: ArchivePlan) -> ExportArchivePlanResponse:
        """Build from what the export counted."""
        return cls(
            contents=ExportContentsResponse.from_domain(plan.contents),
            files=plan.files,
            files_size=plan.files_size,
            rounds_places=plan.rounds_places,
            problem=plan.problem,
        )


class CollectionExportOptionsResponse(BaseModel):
    """How a collection can go into a file."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "smart": True,
                    "definition_problem": (
                        "a collection condition cannot be in a bundle"
                    ),
                }
            ]
        }
    )

    smart: bool = Field(
        description="Whether it is a smart collection, which offers a choice."
    )
    definition_problem: str | None = Field(
        description="Why its conditions cannot go in a file, or null when they can; "
        + "a snapshot is open either way."
    )

    @classmethod
    def from_domain(
        cls, options: CollectionExportOptions
    ) -> CollectionExportOptionsResponse:
        """Build from what the use case worked out."""
        return cls(smart=options.smart, definition_problem=options.definition_problem)


class BundleFileResponse(BaseModel):
    """A bundle file as exported, ready to save and import again."""

    model_config = ConfigDict(json_schema_extra={"examples": [BUNDLE_EXAMPLE]})

    format: str = Field(description="The file format, such as `menagerist-bundle`.")
    version: int = Field(description="The version of that format.")
    exported_at: str | None = Field(
        default=None, description="When the file was made, as an ISO 8601 time (UTC)."
    )
    app_version: str | None = Field(
        default=None, description="The Menagerist version that made the file."
    )
    presets: list[BundlePresetEntry] = Field(
        description="The saved lists, fields and groups; each `ref` is its id."
    )
    relationship_types: list[BundleRelationshipTypeExport] = Field(
        description="The connection types exported."
    )
    item_types: list[BundleItemTypeEntry] = Field(
        description="The item types exported."
    )
    items: list[BundleItemEntry] = Field(description="The items exported.")
    connections: list[BundleConnectionEntry] = Field(
        description="The connections between the items exported."
    )
    collections: list[BundleCollectionEntry] = Field(
        description="The collections exported."
    )


IMPORT_PLAN_EXAMPLE: dict[str, Any] = {
    "ready": True,
    "blockers": [],
    "entities": [
        {
            "kind": "preset",
            "ref": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e30",
            "label": "Condition grades",
            "action": "unchanged",
            "changed": [],
            "kept": [],
            "deleted": False,
            "reason": "You already have one the same.",
        }
    ],
}


class ImportPlanResponse(BaseModel):
    """What importing a file would do, worked out without writing anything."""

    model_config = ConfigDict(json_schema_extra={"examples": [IMPORT_PLAN_EXAMPLE]})

    ready: bool = Field(description="Whether importing would go ahead.")
    blockers: list[PlanBlockerResponse] = Field(
        description="Problems with the whole file that stop the import."
    )
    entities: list[PlannedEntityResponse] = Field(
        description="Everything in the file, in the order importing makes it."
    )
    made_at: datetime | None = Field(
        default=None,
        description="When the file says it was made; null for a file that does not.",
    )
    made_by_version: str | None = Field(
        default=None,
        description="The Menagerist version the file says made it, or null.",
    )

    made_by_newer_version: bool = Field(
        default=False,
        description=(
            "Whether the file was made by a newer Menagerist than this one, "
            + "which may hold things this version does not understand."
        ),
    )

    @classmethod
    def from_domain(cls, plan: Plan) -> ImportPlanResponse:
        """Build from the file's plan."""
        return cls(
            ready=plan.ready,
            blockers=blockers_from_domain(plan),
            entities=entities_from_domain(plan),
            made_at=plan.made_at,
            made_by_version=plan.made_by_version,
            made_by_newer_version=plan.made_by_newer_version,
        )


IMPORT_RESULT_EXAMPLE: dict[str, Any] = {
    "created": 1,
    "skipped": 1,
    "presets_created": 1,
    "presets_skipped": 1,
}


_PICTURE_PROBLEM: dict[str, Any] = {
    "row": 5,
    "column": "Cover",
    "name": "sleeve.jpg",
    "message": "it is not in the zip",
}
_PICTURES_EXAMPLE: dict[str, Any] = {
    "files": 1204,
    "files_size": 398458880,
    "unused": 3,
    "links": 12,
    "problem_count": 1,
    "problems": [_PICTURE_PROBLEM],
}


class PictureProblemResponse(BaseModel):
    """A cell that names a file which cannot be used. Its row is still imported."""

    model_config = ConfigDict(json_schema_extra={"examples": [_PICTURE_PROBLEM]})

    row: int = Field(description="The spreadsheet row; the header is row 1.")
    column: str = Field(description="What the column fills, such as `Cover`.")
    name: str = Field(description="The file name in the cell.")
    message: str = Field(description="Why it cannot be used.")


class PictureReportResponse(BaseModel):
    """What the files zipped with a CSV, or at its web addresses, come to."""

    model_config = ConfigDict(json_schema_extra={"examples": [_PICTURES_EXAMPLE]})

    files: int = Field(description="How many pictures and files the rows name.")
    files_size: int = Field(description="How much space they will take, in bytes.")
    unused: int = Field(description="How many files in the zip no row names.")
    links: int = Field(
        default=0,
        description=(
            "How many web addresses the rows give, fetched when the import runs. Their "
            + "size is not known until then, so it is not in `files_size`."
        ),
    )
    problem_count: int = Field(description="How many names cannot be used.")
    problems: list[PictureProblemResponse] = Field(
        description="The names that cannot be used, the first 20 of them."
    )

    @classmethod
    def from_domain(cls, report: PictureReport) -> PictureReportResponse:
        """Build from what matching the names found."""
        return cls(
            files=report.files,
            files_size=report.files_size,
            unused=report.unused,
            links=report.links,
            problem_count=len(report.problems),
            problems=[
                PictureProblemResponse(
                    row=p.row, column=p.column, name=p.name, message=p.message
                )
                for p in report.problems[:MAX_LISTED_PROBLEMS]
            ],
        )


class ItemImportPlanResponse(ImportPlanResponse):
    """What importing a CSV would do, and what its pictures come to."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{**IMPORT_PLAN_EXAMPLE, "pictures": _PICTURES_EXAMPLE}]
        }
    )

    pictures: PictureReportResponse | None = Field(
        default=None, description="Null for a CSV that came without a zip."
    )

    @classmethod
    def from_plan(cls, plan: Plan) -> ItemImportPlanResponse:
        """Build from the file's plan."""
        pictures = plan.pictures
        return cls(
            **dict(ImportPlanResponse.from_domain(plan)),
            pictures=(
                None
                if pictures is None
                else PictureReportResponse.from_domain(pictures)
            ),
        )


class BundleFilePlanResponse(ImportPlanResponse):
    """What importing an uploaded file would do, and the files that come with it."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{**IMPORT_PLAN_EXAMPLE, "files": 214, "files_size": 398458880}]
        }
    )

    files: int = Field(description="How many pictures and files will be attached.")
    files_size: int = Field(description="How much space they will take, in bytes.")

    @classmethod
    def from_stored(cls, stored: StoredBundlePlan) -> BundleFilePlanResponse:
        """Build from the file's plan and what comes with it."""
        return cls(
            **dict(ImportPlanResponse.from_domain(stored.plan)),
            files=stored.files,
            files_size=stored.files_size,
        )


class ImportResultResponse(BaseModel):
    """What importing a file created, and what you already had."""

    model_config = ConfigDict(json_schema_extra={"examples": [IMPORT_RESULT_EXAMPLE]})

    created: int = Field(description="Everything added.")
    skipped: int = Field(description="Everything you already had, so left as it is.")
    presets_created: int = Field(description="Saved lists, fields or groups added.")
    presets_skipped: int = Field(
        description="Saved lists, fields or groups you already had."
    )

    @classmethod
    def from_domain(cls, applied: AppliedBundle) -> ImportResultResponse:
        """Build from what applying the file did."""
        return cls(
            created=applied.total_created,
            skipped=applied.total_skipped,
            presets_created=applied.created.get(EntityKind.PRESET, 0),
            presets_skipped=applied.skipped.get(EntityKind.PRESET, 0),
        )
