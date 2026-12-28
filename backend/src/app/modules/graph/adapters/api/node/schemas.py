import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Annotated, Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.graph.adapters.api.node_type.schemas import (
    NODE_TYPE_EXAMPLE,
    NodeTypeResponse,
)
from app.modules.graph.application.create_node import CreateNodeCommand
from app.modules.graph.application.delete_nodes import DeleteNodesCommand
from app.modules.graph.application.duplicate_node import DuplicateNodeCommand
from app.modules.graph.application.map_connections import MAX_ITEMS, MAX_STEPS
from app.modules.graph.application.tag_nodes import TagNodesCommand
from app.modules.graph.application.timeline import (
    MAX_BANDS,
    MAX_EVENTS,
    MAX_LANES,
    ChosenField,
    ListTimelineConnectionsQuery,
    ListTimelineLanesQuery,
    ListTimelineQuery,
    ListUndatedQuery,
    ShownItems,
    SummariseTimelineLanesQuery,
    SummariseTimelineQuery,
)
from app.modules.graph.application.undo_item_change import UndoOutcome  # noqa: TC001
from app.modules.graph.application.undo_run import UndoRunOutcome  # noqa: TC001
from app.modules.graph.application.update_node import UpdateNodeCommand
from app.modules.graph.domain.expression_functions import Money, Value
from app.modules.graph.domain.history import (
    ChangeCause,
    ChangeCount,
    HistoryEntry,
    SubjectKind,
)
from app.modules.graph.domain.location import Box
from app.modules.graph.domain.query import ItemFieldUse, TypeCount  # noqa: TC001
from app.modules.graph.domain.timeline import (
    ConnectionKind,
    DateField,
    DateOn,
    Lane,
    LaneFilter,
    Span,
    TimelineScale,
)
from app.modules.graph.domain.undo import SkipReason as UndoSkipReason
from app.platform.request_model import RequestModel
from app.shared_kernel.dates import DateParts
from app.shared_kernel.paging import SortOrder, decode_cursor

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.modules.graph.application.aggregate_nodes import AggregateNodesResult
    from app.modules.graph.application.connection_matches import ConnectionMatch
    from app.modules.graph.application.get_computed_values import ComputedValue
    from app.modules.graph.application.map_connections import MapConnectionsResult
    from app.modules.graph.application.map_nodes import MapNodesResult
    from app.modules.graph.application.preview_duplicate import DuplicatePreview
    from app.modules.graph.application.search_node_counts import SearchCount
    from app.modules.graph.application.search_nodes import SearchNodesResult
    from app.modules.graph.application.timeline import (
        TimelineBands,
        TimelineLanes,
        TimelinePage,
        TimelineSummary,
        UndatedPage,
    )
    from app.modules.graph.domain.aggregate import MeasureValue
    from app.modules.graph.domain.node import Node
    from app.modules.graph.ports.item_covers import CoverThumbnail, SourcePicture

# Written out, not an alias, so the schema lists the functions inline.
_Function = Literal["count", "missing", "sum", "avg", "min", "max", "distinct"]

_NODE_EXAMPLE: dict[str, Any] = {
    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
    "name": "Alien",
    "type": "film",
    "description": "A 1979 science fiction horror film directed by Ridley Scott.",
    "attributes": {"year": 1979},
    "favourite": False,
    "tags": ["sci-fi", "horror"],
    "extra_schema": None,
    "cover_thumbnail_sizes": [],
    "created_at": "2026-08-23T10:14:44.465954Z",
    "updated_at": "2026-08-23T10:14:44.465954Z",
    "edited_at": "2026-08-23T10:14:44.465954Z",
}

_NODE_MINIMAL_EXAMPLE: dict[str, Any] = {
    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e11",
    "name": "Untitled capture",
    "type": None,
    "description": None,
    "attributes": {},
    "favourite": False,
    "tags": [],
    "extra_schema": None,
    "cover_thumbnail_sizes": [],
    "created_at": "2026-08-23T10:14:44.465954Z",
    "updated_at": "2026-08-23T10:14:44.465954Z",
    "edited_at": "2026-08-23T10:14:44.465954Z",
}


class DeleteNodesRequest(RequestModel):
    """Request body for deleting several items at once (at most 200)."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "ids": [
                        "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
                        "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e11",
                    ]
                }
            ]
        }
    )

    ids: list[uuid.UUID] = Field(description="The items to delete.")

    def to_command(self) -> DeleteNodesCommand:
        """Convert this request into a `DeleteNodesCommand`."""
        return DeleteNodesCommand(node_ids=self.ids)


class TagNodesRequest(RequestModel):
    """Request body for adding and removing tags on several items at once."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "ids": ["01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10"],
                    "add": ["to-watch"],
                    "remove": ["watched"],
                }
            ]
        }
    )

    ids: list[uuid.UUID] = Field(description="The items to change.")
    add: list[str] = Field(default_factory=list, description="Tags to add.")
    remove: list[str] = Field(default_factory=list, description="Tags to remove.")

    def to_command(self) -> TagNodesCommand:
        """Convert this request into a `TagNodesCommand`."""
        return TagNodesCommand(node_ids=self.ids, add=self.add, remove=self.remove)


class TagNodesResponse(BaseModel):
    """How many of the items the tag change altered."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"changed": 3}]})

    changed: int = Field(description="Items whose tags changed; the rest matched.")


class DuplicateNodeRequest(RequestModel):
    """Request body for copying an item. The copy's `name` is required.

    The original's fields and tags are always copied. Each flag adds one more
    thing from it; connections, media and cover default to off, collections to on.
    Made as another type, the copy takes only the values that type has a field for.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"name": "Copy of Alien"},
                {
                    "name": "Alien (director's cut)",
                    "copy_relationships": True,
                    "copy_media": True,
                    "copy_cover": True,
                    "copy_collections": False,
                },
                {"name": "Keanu Reeves", "type": "person"},
            ]
        }
    )

    name: str = Field(description="The copy's name.")
    copy_relationships: bool = Field(
        description="Also copy the item's connections.", default=False
    )
    copy_media: bool = Field(
        description="Also attach the item's media to the copy.", default=False
    )
    copy_cover: bool = Field(
        description="Also give the copy the item's cover.", default=False
    )
    copy_collections: bool = Field(
        description="Also add the copy to the item's collections.", default=True
    )
    type: str | None = Field(
        description="Make the copy as this item type; none keeps the original's.",
        default=None,
    )
    clear_type: bool = Field(
        description="Make the copy with no item type; wins over `type`.",
        default=False,
    )
    keep_unmatched: bool = Field(
        description=(
            "When the type changes, also copy the values it has no field for, "
            + "and the item's own fields."
        ),
        default=False,
    )

    def to_command(self, node_id: uuid.UUID) -> DuplicateNodeCommand:
        """Convert this request into a `DuplicateNodeCommand` for `node_id`."""
        return DuplicateNodeCommand(
            node_id=node_id,
            name=self.name,
            copy_relationships=self.copy_relationships,
            copy_media=self.copy_media,
            copy_cover=self.copy_cover,
            copy_collections=self.copy_collections,
            type=self.type,
            clear_type=self.clear_type,
            keep_unmatched=self.keep_unmatched,
        )


class LeftBehindResponse(BaseModel):
    """A value a copy would not take with it."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"key": "ink", "label": "Ink"}]}
    )

    key: str = Field(description="The field key.")
    label: str = Field(description="What the field is called on the original.")


class DuplicatePreviewResponse(BaseModel):
    """What a copy made as another type would leave behind."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"left_behind": [{"key": "ink", "label": "Ink"}]}]
        }
    )

    left_behind: list[LeftBehindResponse] = Field(
        description="Values the chosen type has no field for."
    )

    @classmethod
    def from_preview(cls, preview: DuplicatePreview) -> DuplicatePreviewResponse:
        """Convert a `DuplicatePreview` into a response."""
        return cls(
            left_behind=[
                LeftBehindResponse(key=f.key, label=f.label)
                for f in preview.left_behind
            ]
        )


class CreateNodeRequest(RequestModel):
    """Request body for creating a node. Only `name` is required."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "Alien",
                    "type": "film",
                    "description": (
                        "A 1979 science fiction horror "
                        + "film directed by Ridley Scott."
                    ),
                    "attributes": {"year": 1979},
                },
                {"name": "Quick capture"},
            ]
        }
    )

    name: str = Field(description="The item's name.")
    type: str | None = Field(
        description="The slug of its item type; none for an untyped item.", default=None
    )
    description: str | None = Field(
        description="Free text about the item.", default=None
    )
    attributes: dict[str, Any] = Field(
        description="Its field values, keyed by field key.", default_factory=dict
    )
    favourite: bool = Field(description="Whether it is a favourite.", default=False)
    tags: list[str] = Field(description="Its tags.", default_factory=list)
    extra_schema: dict[str, Any] | None = Field(
        description="Fields of its own, beyond its type's, as a JSON Schema.",
        default=None,
    )

    @field_validator("type", mode="before")
    @classmethod
    def coerce_empty_type_to_none(cls, v: object) -> object:
        """Treat an empty or whitespace-only type string as absent."""
        if isinstance(v, str) and not v.strip():
            return None
        return v

    def to_command(self) -> CreateNodeCommand:
        """Convert this request into a `CreateNodeCommand`."""
        return CreateNodeCommand(
            name=self.name,
            type=self.type,
            description=self.description,
            attributes=self.attributes,
            favourite=self.favourite,
            tags=self.tags,
            extra_schema=self.extra_schema,
        )


class UpdateNodeRequest(RequestModel):
    """Request body for updating a node. Omitted fields are left unchanged.

    `type` sets or changes the item type, and `null` removes it (leave it out to
    keep it). The
    item keeps its attribute values either way; ones the new type has no field for
    simply have no field to show them.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "Alien (1979)",
                    "description": "Now with a corrected release year.",
                    "attributes": {"year": 1979},
                }
            ]
        }
    )

    name: str | None = Field(description="The item's name.", default=None)
    type: str | None = Field(
        description="The slug of its item type; null makes it untyped.", default=None
    )
    description: str | None = Field(
        description="Free text about the item.", default=None
    )
    attributes: dict[str, Any] | None = Field(
        description="Its field values, keyed by field key; replaces them all.",
        default=None,
    )
    favourite: bool | None = Field(
        description="Whether it is a favourite.", default=None
    )
    tags: list[str] | None = Field(
        description="Its tags; replaces them all.", default=None
    )
    extra_schema: dict[str, Any] | None = Field(
        description="Fields of its own, beyond its type's, as a JSON Schema.",
        default=None,
    )

    def to_command(self, node_id: uuid.UUID) -> UpdateNodeCommand:
        """Convert this request into an `UpdateNodeCommand` for `node_id`."""
        return UpdateNodeCommand(
            node_id=node_id,
            name=self.name,
            type=self.type,
            clear_type="type" in self.model_fields_set and self.type is None,
            description=self.description,
            attributes=self.attributes,
            favourite=self.favourite,
            tags=self.tags,
            extra_schema=self.extra_schema,
        )


class PromoteExtraSchemaFieldRequest(RequestModel):
    """Request body for promoting a field its items carry onto their item type."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"node_type_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20"},
                {
                    "node_type_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20",
                    "from_item": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
                },
            ]
        }
    )

    node_type_id: uuid.UUID = Field(description="The item type to move the field to.")
    from_item: uuid.UUID | None = Field(
        default=None,
        description="An item carrying the field, whose definition the type gets.",
    )


class NodeConnectionMatchResponse(BaseModel):
    """The connection that held the text a search found an item by."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"item": "Corner shop", "text": "Signed copy"}]}
    )

    item: str = Field(description="The name of the item at the connection's other end.")
    text: str = Field(description="The text on the connection that matched.")


class CoverSizeResponse(BaseModel):
    """One of the larger thumbnails kept beside a cover's small one."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "width": 640,
                    "height": 480,
                    "url": "/api/v1/media/0197c3e0/thumbnail?size=640",
                }
            ]
        }
    )

    width: int = Field(description="Its width in pixels, upright.")
    height: int = Field(description="Its height in pixels, upright.")
    url: str = Field(description="Where to fetch it.")


class NodeSourcePictureResponse(BaseModel):
    """A picture a source offers for an item, shown live and credited to it."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "provider": "tmdb",
                    "ref": "abc123.jpg",
                    "url": "/api/v1/enrichment/sources/tmdb/images/abc123.jpg",
                }
            ]
        }
    )

    provider: str = Field(description="Key of the source that offers the picture.")
    ref: str = Field(description="The source's reference to the picture.")
    url: str = Field(description="Where the app serves the small picture from.")


class ComputedValueResponse(BaseModel):
    """What one computed field gives for an item."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "key": "age",
                    "type": "number",
                    "value": 42,
                    "currency": None,
                    "approximate": True,
                }
            ]
        }
    )

    key: str = Field(description="The computed field's key.")
    type: Literal["number", "text", "date", "partialdate", "boolean", "money"] = Field(
        description="The kind of value it gives."
    )
    value: str | float | bool | None = Field(
        description="The value: a number or an amount, text, a date or partial date "
        + "as `YYYY`, `YYYY-MM` or `YYYY-MM-DD`, or a yes or no. Null when it cannot "
        + "be worked out, such as an age with no birthday."
    )
    currency: str | None = Field(
        description="The currency of an amount; null for any other kind.", default=None
    )
    approximate: bool = Field(
        description="True when the value is only as exact as inputs that were partly "
        + "written, such as an age from a birth year alone."
    )

    @classmethod
    def from_domain(cls, computed: ComputedValue) -> ComputedValueResponse:
        """Build a response from a worked-out value."""
        value = computed.value
        currency = value.currency if isinstance(value, Money) else None
        return cls(
            key=computed.key,
            type=computed.type.value,
            value=_plain(value.amount if isinstance(value, Money) else value),
            currency=currency,
            approximate=computed.approximate,
        )


def _plain(value: Value | None) -> str | float | bool | None:
    """A worked-out value as JSON writes it."""
    if isinstance(value, DateParts):
        return value.iso()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return None if isinstance(value, Money) else value


class NodeResponse(BaseModel):
    """A node as returned by the API."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [_NODE_EXAMPLE, _NODE_MINIMAL_EXAMPLE]}
    )

    id: uuid.UUID = Field(description="The item's id.")
    name: str = Field(description="Its name.")
    type: str | None = Field(
        description="The slug of its item type; null if untyped.", default=None
    )
    description: str | None = Field(description="Free text about it.", default=None)
    attributes: dict[str, Any] = Field(
        description="Its field values, keyed by field key."
    )
    favourite: bool = Field(description="Whether it is a favourite.")
    tags: list[str] = Field(description="Its tags.")
    extra_schema: dict[str, Any] | None = Field(
        description="Fields of its own, beyond its type's, as a JSON Schema.",
        default=None,
    )
    created_at: datetime = Field(description="When it was created.")
    updated_at: datetime = Field(description="When it last changed.")
    edited_at: datetime | None = Field(
        description="When its owner last worked on it; null if they never have, as "
        + "for an item only imported."
    )
    computed: list[ComputedValueResponse] | None = Field(
        description="Its type's computed fields, worked out as of today (UTC) and "
        + "never stored, so an age is right on the day it is read. Fetching or "
        + "updating one item fills it in. A list or search fills it in only for an "
        + "item whose type shows a computed field on its cards (a card highlight, or "
        + "a progress highlight that reads one); null where the response does not "
        + "say, and empty for an item whose type has none.",
        default=None,
    )
    source_picture: NodeSourcePictureResponse | None = Field(
        description="For an item with no cover, the picture a source it is matched to "
        + "offers, shown live and not stored. Only lists, searches and the random pick "
        + "fill it in; null if there is none, the item has a cover, or this response "
        + "does not say.",
        default=None,
    )
    matched_connection: NodeConnectionMatchResponse | None = Field(
        description="For an item a text search found by text on one of its "
        + "connections, which one. Only lists that read connections fill it in, and "
        + "only where the item's own words do not explain the match; null otherwise.",
        default=None,
    )
    cover_thumbnail_url: str | None = Field(
        description="Where to fetch its cover's thumbnail. Only lists, searches and "
        + "the random pick fill it in, so a card can show its picture without a "
        + "request of its own; null if it has no cover or this response does not say.",
        default=None,
    )
    cover_thumbnail_sizes: list[CoverSizeResponse] = Field(
        description="The larger thumbnails kept beside the cover's, each with its "
        + "shape, so a card on a sharp screen can fetch more pixels. Filled in "
        + "where `cover_thumbnail_url` is; empty for a cover with no larger ones, "
        + "or when this response does not say."
    )

    @classmethod
    def from_domain(
        cls,
        node: Node,
        *,
        cover: CoverThumbnail | None = None,
        source_picture: SourcePicture | None = None,
        matched_connection: ConnectionMatch | None = None,
        computed: Sequence[ComputedValue] | None = None,
    ) -> NodeResponse:
        """Build a response from a domain `Node`."""
        return cls(
            computed=(
                None
                if computed is None
                else [ComputedValueResponse.from_domain(v) for v in computed]
            ),
            cover_thumbnail_url=None if cover is None else cover.url,
            cover_thumbnail_sizes=(
                []
                if cover is None
                else [
                    CoverSizeResponse(width=s.width, height=s.height, url=s.url)
                    for s in cover.sizes
                ]
            ),
            matched_connection=(
                None
                if matched_connection is None
                else NodeConnectionMatchResponse(
                    item=matched_connection.item, text=matched_connection.text
                )
            ),
            source_picture=(
                None
                if source_picture is None
                else NodeSourcePictureResponse(
                    provider=source_picture.provider,
                    ref=source_picture.ref,
                    url=source_picture.url,
                )
            ),
            id=node.id,
            name=node.name,
            type=node.type,
            description=node.description,
            attributes=node.attributes,
            favourite=node.favourite,
            tags=node.tags,
            extra_schema=node.extra_schema,
            created_at=node.created_at,
            updated_at=node.updated_at,
            edited_at=node.edited_at,
        )


class NodeContentsEntryResponse(BaseModel):
    """An item found inside another, and how many steps in it sits."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"item": _NODE_EXAMPLE, "depth": 1}]}
    )

    item: NodeResponse
    depth: int = Field(
        description="1 for an item held directly, 2 for one held by that, and so on.",
        examples=[1],
    )


class DeletedNodeResponse(BaseModel):
    """A deleted item as listed in Recently deleted."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
                    "name": "Alien",
                    "type": "film",
                    "deleted_at": "2026-10-25T09:30:12.104233Z",
                },
                {
                    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e11",
                    "name": "Untitled capture",
                    "type": None,
                    "deleted_at": "2026-10-24T18:02:47.551920Z",
                },
            ]
        }
    )

    id: uuid.UUID = Field(description="The item's id.")
    name: str = Field(description="Its name.")
    type: str | None = Field(
        description="The slug of its item type; null if untyped.", default=None
    )
    deleted_at: datetime = Field(description="When it was deleted.")

    @classmethod
    def from_domain(cls, node: Node) -> DeletedNodeResponse:
        """Build a response from a deleted domain `Node`."""
        # The repository only lists deleted rows, so the mark is always set.
        return cls(
            id=node.id,
            name=node.name,
            type=node.type,
            deleted_at=cast("datetime", node.deleted_at),
        )


class NodeSearchRequest(RequestModel):
    """Request body for searching items with a condition tree."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "query": {
                        "v": 1,
                        "where": {
                            "op": "and",
                            "children": [
                                {
                                    "kind": "field",
                                    "type": "film",
                                    "key": "rating",
                                    "op": ">=",
                                    "value": 4,
                                }
                            ],
                        },
                        "sort": [{"by": "name"}],
                    },
                    "limit": 50,
                }
            ]
        }
    )

    query: dict[str, Any] = Field(
        description="The condition tree: `v`, an optional `where` group and `sort`."
    )
    limit: int = Field(
        description="Most items to return on this page.",
        default=50,
        ge=1,
        le=200,
        strict=True,
    )
    cursor: str | None = Field(
        default=None, description="The `next_cursor` of the previous page."
    )


class QueryWarningResponse(BaseModel):
    """A part of the query that no longer applies."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "path": "where.children[0]",
                    "message": "The field 'rating' no longer exists on 'film'.",
                }
            ]
        }
    )

    path: str = Field(
        description="Where it is in the query, such as `where.children[0]`."
    )
    message: str = Field(description="Why it no longer applies.")


class NodeSearchResponse(BaseModel):
    """One page of search results."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "items": [_NODE_EXAMPLE],
                    "total": 1,
                    "total_capped": False,
                    "next_cursor": None,
                    "warnings": [],
                }
            ]
        }
    )

    items: list[NodeResponse] = Field(description="This page of matching items.")
    total: int = Field(description="How many items match.")
    total_capped: bool = Field(
        description="True when `total` is a lower bound, not the exact count."
    )
    next_cursor: str | None = Field(
        description="Pass as `cursor` for the next page; null on the last.",
        default=None,
    )
    warnings: list[QueryWarningResponse] = Field(
        description="Parts of the query that no longer apply."
    )

    @classmethod
    def from_result(cls, result: SearchNodesResult) -> NodeSearchResponse:
        """Build a response from a `SearchNodesResult`."""
        return cls(
            items=[
                NodeResponse.from_domain(
                    node,
                    cover=result.covers.get(node.id),
                    source_picture=result.source_pictures.get(node.id),
                    computed=result.computed.get(node.id),
                    matched_connection=result.connection_matches.get(node.id),
                )
                for node in result.items
            ],
            total=result.total,
            total_capped=result.total_capped,
            next_cursor=result.next_cursor,
            warnings=[
                QueryWarningResponse(path=w.path, message=w.message)
                for w in result.warnings
            ],
        )


class MapAreaSchema(RequestModel):
    """A part of the world, between two latitudes and two longitudes."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"south": 50.26, "west": -5.06, "north": 50.28, "east": -5.04}]
        }
    )

    south: float = Field(description="The southern latitude.", ge=-90, le=90)
    west: float = Field(description="The western longitude.", ge=-180, le=180)
    north: float = Field(description="The northern latitude.", ge=-90, le=90)
    east: float = Field(
        description="The eastern longitude; less than `west` crosses 180 degrees.",
        ge=-180,
        le=180,
    )

    def to_domain(self) -> Box:
        """Return the area as a domain box."""
        return Box(south=self.south, west=self.west, north=self.north, east=self.east)

    @classmethod
    def from_domain(cls, box: Box) -> MapAreaSchema:
        """Build from a domain box."""
        return cls(south=box.south, west=box.west, north=box.north, east=box.east)


class MapFieldSchema(RequestModel):
    """One location field."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"key": "found_at", "sub_key": ""}]}
    )

    key: str = Field(description="The field's key.")
    sub_key: str = Field(default="", description="A table's column, else empty.")


_MAPPED_ITEM_EXAMPLE: dict[str, Any] = {
    "id": "0192a1b2-3c4d-7e5f-8a9b-0c1d2e3f4a5b",
    "name": "Alien",
    "type": "film",
    "steps": 0,
    "connections": 4,
}
_MAPPED_EDGE_EXAMPLE: dict[str, Any] = {
    "id": "0192a1b2-3c4d-7e5f-8a9b-0c1d2e3f4a5c",
    "source_id": "0192a1b2-3c4d-7e5f-8a9b-0c1d2e3f4a5b",
    "target_id": "0192a1b2-3c4d-7e5f-8a9b-0c1d2e3f4a5d",
    "type": "directed-by",
}


class ConnectionsMapRequest(RequestModel):
    """Request body for the items around one, or that a condition tree matches."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "start": "0192a1b2-3c4d-7e5f-8a9b-0c1d2e3f4a5b",
                    "steps": 2,
                    "query": {"v": 1, "where": None, "sort": []},
                }
            ]
        }
    )

    start: uuid.UUID | None = Field(
        default=None,
        description="The item to start from. Without one, every item `query` matches.",
    )
    steps: int = Field(
        default=1,
        description="How many connections away from `start` to go.",
        ge=1,
        le=MAX_STEPS,
        strict=True,
    )
    query: dict[str, Any] = Field(
        default_factory=lambda: {"v": 1},
        description="Which items to show: `v` and an optional `where` group. The start "
        + "is always shown.",
    )
    relationships: list[str] | None = Field(
        default=None,
        description="Slugs of the connection types to follow, with their subtypes; "
        + "every type if null.",
        max_length=200,
    )
    limit: int = Field(
        default=MAX_ITEMS,
        description="The most items to return.",
        ge=1,
        le=MAX_ITEMS,
        strict=True,
    )


class ConnectionsMapItemResponse(BaseModel):
    """An item on a connections map."""

    model_config = ConfigDict(json_schema_extra={"examples": [_MAPPED_ITEM_EXAMPLE]})

    id: uuid.UUID = Field(description="The item.")
    name: str = Field(description="Its name.")
    type: str | None = Field(description="Its item type's slug, if it has one.")
    steps: int | None = Field(
        description="How many connections from the start; null without a start."
    )
    connections: int = Field(
        description="How many connections it has in all, shown here or not."
    )
    cover_thumbnail_url: str | None = Field(
        default=None, description="Where its cover thumbnail can be fetched."
    )


class ConnectionsMapEdgeResponse(BaseModel):
    """A connection between two items on the map."""

    model_config = ConfigDict(json_schema_extra={"examples": [_MAPPED_EDGE_EXAMPLE]})

    id: uuid.UUID = Field(description="The connection.")
    source_id: uuid.UUID = Field(description="The item it runs from.")
    target_id: uuid.UUID = Field(description="The item it runs to.")
    type: str = Field(description="Its connection type's slug.")


class ConnectionsMapResponse(BaseModel):
    """Items and the connections between them."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "items": [_MAPPED_ITEM_EXAMPLE],
                    "connections": [_MAPPED_EDGE_EXAMPLE],
                    "truncated": False,
                    "warnings": [],
                }
            ]
        }
    )

    items: list[ConnectionsMapItemResponse] = Field(
        description="The items, nearest to the start first."
    )
    connections: list[ConnectionsMapEdgeResponse] = Field(
        description="The connections between two of the items, at most 2,000; only "
        + "those of the types in `relationships`, if it was given."
    )
    truncated: bool = Field(
        description="True when items or connections were left out for the limits."
    )
    warnings: list[QueryWarningResponse] = Field(
        description="Parts of the query that no longer apply."
    )

    @classmethod
    def from_result(cls, result: MapConnectionsResult) -> ConnectionsMapResponse:
        """Build a response from a `MapConnectionsResult`."""
        return cls(
            items=[
                ConnectionsMapItemResponse(
                    id=item.node.id,
                    name=item.node.name,
                    type=item.node.type,
                    steps=item.steps,
                    connections=item.connections,
                    cover_thumbnail_url=result.covers.get(item.node.id),
                )
                for item in result.items
            ],
            connections=[
                ConnectionsMapEdgeResponse(
                    id=edge.id,
                    source_id=edge.source_id,
                    target_id=edge.target_id,
                    type=edge.type,
                )
                for edge in result.connections
            ],
            truncated=result.truncated,
            warnings=[
                QueryWarningResponse(path=w.path, message=w.message)
                for w in result.warnings
            ],
        )


class NodeMapRequest(RequestModel):
    """Request body for the places of the items a condition tree matches."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "query": {"v": 1, "where": None, "sort": []},
                    "area": {"south": 49.9, "west": -6.4, "north": 55.8, "east": 1.8},
                    "columns": 16,
                }
            ]
        }
    )

    query: dict[str, Any] = Field(
        description="The condition tree: `v`, an optional `where` group and `sort`."
    )
    area: MapAreaSchema = Field(description="The part of the world to look at.")
    columns: int = Field(
        default=16,
        description="How many squares to cut the area's longer side into.",
        ge=1,
        le=32,
        strict=True,
    )
    field: MapFieldSchema | None = Field(
        default=None, description="Only this field's places; every place if null."
    )


class MapItemResponse(BaseModel):
    """An item at one spot on a map."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "0192a1b2-3c4d-7e5f-8a9b-0c1d2e3f4a5b",
                    "name": "Blue plaque",
                    "type": "plaque",
                }
            ]
        }
    )

    id: uuid.UUID = Field(description="The item.")
    name: str = Field(description="Its name.")
    type: str | None = Field(description="Its item type's slug, if it has one.")
    cover_thumbnail_url: str | None = Field(
        default=None, description="Where its cover thumbnail can be fetched."
    )


class TimelineFieldSchema(BaseModel):
    """A date field, on whichever types have it."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [{"on": "connection", "key": "signed_on", "sub_key": ""}]
        },
    )

    on: DateOn = Field(description="Whether items or connections have it.")
    key: str = Field(description="The field's key.", max_length=200)
    sub_key: str = Field(
        default="", description="The column, for a table's.", max_length=200
    )


# A lane can be named by any text value. Lanes are for short ones; this only bounds a
# request, far beyond any value worth a lane.
MAX_LANE_KEY = 10_000


class TimelineLanesSchema(BaseModel):
    """What splits a timeline into lanes, and which lanes' events to keep."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"by": "related", "relationship": "signed-by", "direction": "out"},
                {"by": "type", "only": ["poster"], "beyond": None},
                {
                    "by": "field",
                    "type": "gig",
                    "key": "venue",
                    "part": "city",
                    "beyond": ["Bristol", "Cardiff"],
                },
            ]
        },
    )

    by: Literal["field", "related", "tag", "type"] = Field(
        description="`field` for a text, choice, multiple-choice, yes/no or location "
        + "field (named with `type` and `key`, or `origin`), `related` for the item "
        + "at the other end of a `relationship`, `type` for the item type, `tag` for "
        + "the tags. An event is in the lanes of the item it is on, or of the items at "
        + "both ends of its connection; a connection of the `relationship` itself is "
        + "in the lane of the item at its far end alone."
    )
    type: str | None = Field(
        None, description="With `by` of field: the item type.", max_length=200
    )
    key: str | None = Field(
        None,
        description="With `by` of field: the field named by its key.",
        max_length=200,
    )
    origin: str | None = Field(
        None,
        description="With `by` of field: the saved field, instead of `type`.",
        max_length=200,
    )
    relationship: str | None = Field(
        None,
        description="With `by` of related: the slug of the relationship.",
        max_length=200,
    )
    direction: Literal["out", "in", "any"] | None = Field(
        None,
        description="With `by` of related: `out` for the items an item points to, "
        + "`in` for those pointing to it, `any` (the default) for either.",
    )
    part: Literal["city", "country", "region"] | None = Field(
        None,
        description="With `by` of a location field: the part of the address that "
        + "names a lane.",
    )
    only: list[Annotated[str, Field(max_length=MAX_LANE_KEY)] | None] | None = Field(
        None,
        description="Keep the events in these lanes, by key; null among them for the "
        + "events in no lane. Null for every lane's.",
        max_length=MAX_LANES,
    )
    beyond: list[Annotated[str, Field(max_length=MAX_LANE_KEY)]] | None = Field(
        None,
        description="Keep too the events in a lane that is not one of these, as an "
        + "Everything else lane would.",
        max_length=MAX_LANES,
    )

    def grouping(self) -> dict[str, Any]:
        """What splits the timeline, as a grouping is written."""
        return self.model_dump(exclude_none=True, exclude={"only", "beyond"})

    def keep(self) -> LaneFilter | None:
        """Which lanes' events to keep; None for every lane's."""
        if self.only is None and self.beyond is None:
            return None
        return LaneFilter(
            keys=frozenset(self.only or ()),
            beyond=None if self.beyond is None else frozenset(self.beyond),
        )


_TIMELINE_QUERY_EXAMPLE: dict[str, Any] = {
    "query": {"v": 1, "where": None, "sort": []},
    "about": "0192a1b2-3c4d-7e5f-8a9b-0c1d2e3f4a5b",
}


class _TimelineRequest(RequestModel):
    """Whose dates to read, for every request about a timeline."""

    model_config = ConfigDict(json_schema_extra={"examples": [_TIMELINE_QUERY_EXAMPLE]})

    query: dict[str, Any] = Field(
        default_factory=lambda: {"v": 1},
        description="Which items: `v` and an optional `where` group. A connection "
        + "counts with such an item at either end. With `about`, which connected "
        + "items count.",
    )
    about: uuid.UUID | None = Field(
        default=None,
        description="One item to read the dates of, with those of its connections.",
    )
    connected: bool = Field(
        default=False,
        description="With `about`, add the dates of the items it is connected to by "
        + "a connection with none of its own.",
    )
    field: TimelineFieldSchema | None = Field(
        default=None, description="Only this field's dates; every date if null."
    )
    lanes: TimelineLanesSchema | None = Field(
        default=None,
        description="Split the events into lanes, and keep some lanes' events. Not "
        + "for the items with no date.",
    )

    def _whose(self) -> dict[str, Any]:
        """The arguments every timeline query shares."""
        return {
            "query": self.query,
            "about": self.about,
            "connected": self.connected,
            "field": ChosenField(**self.field.model_dump()) if self.field else None,
            "lanes": None if self.lanes is None else self.lanes.grouping(),
            "keep": None if self.lanes is None else self.lanes.keep(),
        }


class TimelineConnectionKind(BaseModel):
    """A connection type as read from one of its ends."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"type": "signed-by", "outgoing": True}]},
    )

    type: str = Field(description="The slug of the connection type.")
    outgoing: bool = Field(
        default=True,
        description="Whether it goes from the item to another. Always true of a type "
        + "that reads the same both ways.",
    )

    @classmethod
    def from_domain(cls, kind: ConnectionKind) -> TimelineConnectionKind:
        """Build a response from a `ConnectionKind`."""
        return cls(type=kind.type, outgoing=kind.outgoing)


class TimelineRequest(_TimelineRequest):
    """Request body for a page of dated events."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {**_TIMELINE_QUERY_EXAMPLE, "order": "asc", "limit": 50},
                {
                    **_TIMELINE_QUERY_EXAMPLE,
                    "connected": True,
                    "connections": [{"type": "signed-by", "outgoing": True}],
                },
            ]
        }
    )

    connections: Literal["every"] | list[TimelineConnectionKind] = Field(
        default_factory=list,
        description="What else to say of an item with a date: the items it is "
        + "connected to in these ways, in this order, or in `every` way.",
    )
    without_connections: list[TimelineConnectionKind] = Field(
        default_factory=list,
        description="With `every`, the ways left out: those a person unticked, so "
        + "that a way they have not seen yet is still there.",
    )

    start: str | None = Field(
        default=None,
        description="From this year, month or day, such as `1984` or `1984-03`.",
        max_length=10,
    )
    end: str | None = Field(
        default=None,
        description="To the end of this year, month or day.",
        max_length=10,
    )
    order: SortOrder = Field(
        default=SortOrder.DESC, description="`desc` is the newest first."
    )
    limit: int = Field(
        default=50, description="The most events.", ge=1, le=MAX_EVENTS, strict=True
    )
    cursor: str | None = Field(
        default=None,
        description="The `next_cursor` of the previous page.",
        max_length=1024,
    )

    def to_query(self) -> ListTimelineQuery:
        """Convert this request into a `ListTimelineQuery`."""
        return ListTimelineQuery(
            **self._whose(),
            span=Span(start=self.start, end=self.end),
            newest_first=self.order is SortOrder.DESC,
            limit=self.limit,
            after=None if self.cursor is None else decode_cursor(self.cursor),
            connections="every"
            if self.connections == "every"
            else tuple(
                ConnectionKind(**kind.model_dump()) for kind in self.connections
            ),
            without_connections=tuple(
                ConnectionKind(**kind.model_dump()) for kind in self.without_connections
            ),
        )


class TimelineConnectionsRequest(_TimelineRequest):
    """Request body for the kinds of connection a timeline's items have."""

    def to_query(self) -> ListTimelineConnectionsQuery:
        """Convert this request into a `ListTimelineConnectionsQuery`."""
        return ListTimelineConnectionsQuery(**self._whose())


class TimelineLanesRequest(_TimelineRequest):
    """Request body for the lanes a timeline splits into."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "query": {"v": 1},
                    "lanes": {
                        "by": "related",
                        "relationship": "signed-by",
                        "direction": "out",
                    },
                    "limit": 100,
                }
            ]
        }
    )

    lanes: TimelineLanesSchema = Field(
        description="What splits the timeline into lanes. `only` and `beyond` are "
        + "not read: every lane is counted."
    )
    limit: int = Field(
        default=100,
        description="The most lanes, the busiest first, beside the lane of events "
        + "in no other, which is always listed.",
        ge=1,
        le=MAX_LANES,
        strict=True,
    )

    def to_query(self) -> ListTimelineLanesQuery:
        """Convert this request into a `ListTimelineLanesQuery`."""
        return ListTimelineLanesQuery(**self._whose(), limit=self.limit)


class TimelineBandSchema(BaseModel):
    """Which lanes' events one band holds."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [{"only": ["poster"]}, {"beyond": ["poster", "film"]}]
        },
    )

    only: list[Annotated[str, Field(max_length=MAX_LANE_KEY)] | None] | None = Field(
        None,
        description="The events in these lanes, by key; null among them for the "
        + "events in no lane.",
        max_length=MAX_LANES,
    )
    beyond: list[Annotated[str, Field(max_length=MAX_LANE_KEY)]] | None = Field(
        None,
        description="The events too in a lane that is not one of these, as an "
        + "Everything else lane holds.",
        max_length=MAX_LANES,
    )

    def keep(self) -> LaneFilter:
        """Which lanes' events the band holds."""
        return LaneFilter(
            keys=frozenset(self.only or ()),
            beyond=None if self.beyond is None else frozenset(self.beyond),
        )


class TimelineBandsRequest(_TimelineRequest):
    """Request body for how many events each period has in each of a few lanes."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "query": {"v": 1},
                    "lanes": {
                        "by": "related",
                        "relationship": "signed-by",
                        "direction": "out",
                    },
                    "bands": [{"only": ["poster"]}, {"only": [None]}],
                    "scale": "month",
                }
            ]
        }
    )

    lanes: TimelineLanesSchema = Field(
        description="What splits the timeline into lanes. `only` and `beyond` are "
        + "not read: each band says its own."
    )
    bands: list[TimelineBandSchema] = Field(
        description="The bands to count, each one lane or a few.",
        min_length=1,
        max_length=MAX_BANDS,
    )
    scale: TimelineScale = Field(
        default=TimelineScale.MONTH, description="How long a period is."
    )

    def to_query(self) -> SummariseTimelineLanesQuery:
        """Convert this request into a `SummariseTimelineLanesQuery`."""
        return SummariseTimelineLanesQuery(
            **self._whose(),
            bands=[band.keep() for band in self.bands],
            scale=self.scale,
        )


class TimelineSummaryRequest(_TimelineRequest):
    """Request body for how many events each period has."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{**_TIMELINE_QUERY_EXAMPLE, "scale": "year"}]}
    )

    scale: TimelineScale = Field(
        default=TimelineScale.YEAR, description="How long a period is."
    )

    def to_query(self) -> SummariseTimelineQuery:
        """Convert this request into a `SummariseTimelineQuery`."""
        return SummariseTimelineQuery(**self._whose(), scale=self.scale)


class UndatedRequest(_TimelineRequest):
    """Request body for a page of the matching items that have no date."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"query": {"v": 1}, "limit": 50}]}
    )

    limit: int = Field(
        default=50, description="The most items.", ge=1, le=MAX_EVENTS, strict=True
    )
    cursor: uuid.UUID | None = Field(
        default=None, description="The `next_cursor` of the previous page."
    )

    def to_query(self) -> ListUndatedQuery:
        """Convert this request into a `ListUndatedQuery`."""
        return ListUndatedQuery(**self._whose(), limit=self.limit, after=self.cursor)


_TIMELINE_EVENT_EXAMPLE: dict[str, Any] = {
    "date": "2023-05",
    "field": {
        "on": "connection",
        "type": "signed-by",
        "key": "signed_on",
        "sub_key": "",
        "label": "Signed on",
    },
    "position": 0,
    "item": {
        "id": "0192a1b2-3c4d-7e5f-8a9b-0c1d2e3f4a5b",
        "name": "Alien poster",
        "type": "poster",
        "cover_thumbnail_url": None,
    },
    "other": {
        "id": "0192a1b2-3c4d-7e5f-8a9b-0c1d2e3f4a5c",
        "name": "Sigourney Weaver",
        "type": "person",
        "cover_thumbnail_url": None,
    },
    "connection_id": "0192a1b2-3c4d-7e5f-8a9b-0c1d2e3f4a5d",
    "attributes": {"inscription": "Stay frosty"},
    "connections": [],
    "lanes": [],
}
_TIMELINE_CONNECTED_EXAMPLE: dict[str, Any] = {
    "type": "at",
    "outgoing": True,
    "items": [
        {
            "id": "0192a1b2-3c4d-7e5f-8a9b-0c1d2e3f4a5e",
            "name": "Harbour Comic Con 2018",
        }
    ],
    "total": 1,
}


class TimelineDateFieldResponse(BaseModel):
    """The field a date is in."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [_TIMELINE_EVENT_EXAMPLE["field"]]}
    )

    on: DateOn = Field(description="Whether an item or a connection has it.")
    type: str = Field(description="The slug of the item type or connection type.")
    key: str = Field(description="The field's key.")
    sub_key: str = Field(description="The column, for a table's; otherwise empty.")
    label: str = Field(description="What the field is called.")

    @classmethod
    def from_domain(cls, field: DateField) -> TimelineDateFieldResponse:
        """Build a response from a `DateField`."""
        return cls(
            on=field.on,
            type=field.type,
            key=field.key,
            sub_key=field.sub_key,
            label=field.label or field.key,
        )


class TimelineThroughResponse(BaseModel):
    """How an item with a date is joined to the one a timeline is about."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"type": "attended", "outgoing": True}]}
    )

    type: str = Field(description="The slug of the connection type.")
    outgoing: bool = Field(
        description="Whether the connection goes to the item with the date."
    )


class TimelineNamedItemResponse(BaseModel):
    """An item named under an event."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [_TIMELINE_CONNECTED_EXAMPLE["items"][0]]}
    )

    id: uuid.UUID = Field(description="The item.")
    name: str = Field(description="Its name.")


class TimelineConnectedResponse(BaseModel):
    """What an item with a date is connected to in one way."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [_TIMELINE_CONNECTED_EXAMPLE]}
    )

    type: str = Field(description="The slug of the connection type.")
    outgoing: bool = Field(
        description="Whether it goes from the item with the date to these."
    )
    items: list[TimelineNamedItemResponse] = Field(
        description="The first few, in the order they were connected."
    )
    total: int = Field(description="How many there are.")


class TimelineLaneResponse(BaseModel):
    """One lane an event is in."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"key": "poster", "label": None},
            ]
        }
    )

    key: str | None = Field(
        description="What names it: a value, a type or tag slug, or a related item's "
        + "id. Null for the events in no other lane."
    )
    label: str | None = Field(
        default=None, description="A related item's name; otherwise null."
    )

    @classmethod
    def from_domain(cls, lane: Lane) -> TimelineLaneResponse:
        """Build a response from a `Lane`."""
        return cls(key=lane.key, label=lane.label)


_TIMELINE_LANE_EXAMPLE: dict[str, Any] = {
    "key": "poster",
    "label": None,
    "count": 7,
    "first": "1982",
    "last": "2023-11",
}


class TimelineLaneCountResponse(TimelineLaneResponse):
    """One lane, with how many events it has and when."""

    model_config = ConfigDict(json_schema_extra={"examples": [_TIMELINE_LANE_EXAMPLE]})

    count: int = Field(description="How many events it has.")
    first: str = Field(description="The earliest of their dates.")
    last: str = Field(description="The latest of their dates.")


class TimelineLanesResponse(BaseModel):
    """The lanes a timeline splits into, the busiest first."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "lanes": [_TIMELINE_LANE_EXAMPLE],
                    "more": 0,
                    "warnings": [],
                }
            ]
        }
    )

    lanes: list[TimelineLaneCountResponse] = Field(
        description="Those with any events; the lane of events in no other comes last."
    )
    more: int = Field(
        description="How many more lanes with a key there are than were listed."
    )
    warnings: list[QueryWarningResponse] = Field(
        description="Parts of the query that no longer apply."
    )

    @classmethod
    def from_result(cls, found: TimelineLanes) -> TimelineLanesResponse:
        """Build a response from `TimelineLanes`."""
        return cls(
            lanes=[
                TimelineLaneCountResponse(
                    key=one.lane.key,
                    label=one.lane.label,
                    count=one.count,
                    first=one.first,
                    last=one.last,
                )
                for one in found.lanes
            ],
            more=found.more,
            warnings=[
                QueryWarningResponse(path=w.path, message=w.message)
                for w in found.warnings
            ],
        )


class TimelineEventResponse(BaseModel):
    """One date, and the item or the two connected items it is about."""

    model_config = ConfigDict(json_schema_extra={"examples": [_TIMELINE_EVENT_EXAMPLE]})

    date: str = Field(description="A year, a month or a day, as it was written.")
    field: TimelineDateFieldResponse = Field(description="Where the date is.")
    position: int = Field(
        description="The row of a table it is in, from 1; 0 for a field of its own."
    )
    item: MapItemResponse = Field(
        description="The item with the date, or the one its connection goes from."
    )
    other: MapItemResponse | None = Field(
        description="The item the connection goes to; null for an item's own date."
    )
    connection_id: uuid.UUID | None = Field(
        description="The connection with the date; null for an item's own."
    )
    through: TimelineThroughResponse | None = Field(
        default=None,
        description="With `connected`, what joins a connected item with a date; "
        + "otherwise null.",
    )
    attributes: dict[str, Any] = Field(
        description="The stored values of the fields that the item's type shows on its "
        + "cards, or the connection's on its rows, without this date. A table the date "
        + "is in has only that row."
    )
    connections: list[TimelineConnectedResponse] = Field(
        description="What an item is connected to, in the ways asked for; none for "
        + "a date on a connection or of the item the timeline is about."
    )
    lanes: list[TimelineLaneResponse] = Field(
        description="With `lanes`, the lanes it is in, by name; otherwise none.",
    )


class TimelineResponse(BaseModel):
    """A page of dated events in order."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "events": [_TIMELINE_EVENT_EXAMPLE],
                    "next_cursor": "eyJ2IjoxLCJzIjpbXX0",
                    "warnings": [],
                }
            ]
        }
    )

    events: list[TimelineEventResponse] = Field(description="In the order asked for.")
    next_cursor: str | None = Field(
        description="Pass as `cursor` for the next page; null on the last."
    )
    warnings: list[QueryWarningResponse] = Field(
        description="Parts of the query that no longer apply."
    )

    @classmethod
    def from_result(cls, page: TimelinePage) -> TimelineResponse:
        """Build a response from a `TimelinePage`."""
        events: list[TimelineEventResponse] = []
        for event, details in zip(page.events, page.details, strict=True):
            own = event.field.on is DateOn.ITEM
            item = _shown_item(page.items, event.holder_id if own else event.source_id)
            other = None if own else _shown_item(page.items, event.target_id)
            if item is None or (other is None and not own):
                # Deleted since the dates were read.
                continue
            events.append(
                TimelineEventResponse(
                    date=event.value,
                    field=TimelineDateFieldResponse.from_domain(event.field),
                    position=event.position,
                    item=item,
                    other=other,
                    connection_id=None if own else event.holder_id,
                    through=TimelineThroughResponse(
                        type=event.through,
                        outgoing=event.target_id == event.holder_id,
                    )
                    if event.through is not None
                    else None,
                    attributes=details.attributes,
                    connections=[
                        TimelineConnectedResponse(
                            type=one.kind.type,
                            outgoing=one.kind.outgoing,
                            items=[
                                TimelineNamedItemResponse(id=node.id, name=node.name)
                                for node in one.items
                            ],
                            total=one.total,
                        )
                        for one in details.connections
                    ],
                    lanes=[
                        TimelineLaneResponse.from_domain(lane) for lane in event.lanes
                    ],
                )
            )
        return cls(
            events=events,
            next_cursor=page.next.encode() if page.next else None,
            warnings=[
                QueryWarningResponse(path=w.path, message=w.message)
                for w in page.warnings
            ],
        )


def _shown_item(items: ShownItems, node_id: uuid.UUID | None) -> MapItemResponse | None:
    node = None if node_id is None else items.nodes.get(node_id)
    if node is None:
        return None
    return MapItemResponse(
        id=node.id,
        name=node.name,
        type=node.type,
        cover_thumbnail_url=items.covers.get(node.id),
    )


class TimelineConnectionsResponse(BaseModel):
    """The kinds of connection there are to show under a timeline's events."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"connections": [{"type": "signed-by", "outgoing": True}]}]
        }
    )

    connections: list[TimelineConnectionKind] = Field(
        description="Those the items with a date have, in the order `every` gives."
    )


class TimelinePeriodResponse(BaseModel):
    """How many events one period has."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"start": "1984", "count": 12}]}
    )

    start: str = Field(
        description="`1980` for that decade or year, `1984-03` for that month. By "
        + "month, a date that says only its year is counted under the year."
    )
    count: int = Field(description="How many dates are in it.")


class TimelineBandResponse(BaseModel):
    """How many events one band has, and in each period."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"count": 2, "periods": [{"start": "1984-03", "count": 2}]}]
        }
    )

    count: int = Field(description="How many events it has, each once.")
    periods: list[TimelinePeriodResponse] = Field(
        description="Each with any of its events, the earliest first."
    )


class TimelineBandsResponse(BaseModel):
    """How many events each period has in each band asked for."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "bands": [
                        {"count": 2, "periods": [{"start": "1984-03", "count": 2}]},
                        {"count": 0, "periods": []},
                    ],
                    "warnings": [],
                }
            ]
        }
    )

    bands: list[TimelineBandResponse] = Field(description="In the order asked.")
    warnings: list[QueryWarningResponse] = Field(
        description="Parts of the query that no longer apply."
    )

    @classmethod
    def from_result(cls, found: TimelineBands) -> TimelineBandsResponse:
        """Build a response from `TimelineBands`."""
        return cls(
            bands=[
                TimelineBandResponse(
                    count=sum(p.count for p in band),
                    periods=[
                        TimelinePeriodResponse(start=p.start, count=p.count)
                        for p in band
                    ],
                )
                for band in found.bands
            ],
            warnings=[
                QueryWarningResponse(path=w.path, message=w.message)
                for w in found.warnings
            ],
        )


class TimelineSummaryResponse(BaseModel):
    """How the events are spread over time, and what has no date."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "periods": [{"start": "1984", "count": 12}],
                    "undated": 3,
                    "undated_capped": False,
                    "fields": [_TIMELINE_EVENT_EXAMPLE["field"]],
                    "warnings": [],
                }
            ]
        }
    )

    periods: list[TimelinePeriodResponse] = Field(
        description="Each with any events, the earliest first."
    )
    undated: int = Field(description="How many matching items have no date.")
    undated_capped: bool = Field(
        description="True when `undated` is a lower bound, not the exact count."
    )
    fields: list[TimelineDateFieldResponse] = Field(
        description="The date fields types have, to choose from. An item's own beyond "
        + "its type's are counted but not listed."
    )
    warnings: list[QueryWarningResponse] = Field(
        description="Parts of the query that no longer apply."
    )

    @classmethod
    def from_result(cls, summary: TimelineSummary) -> TimelineSummaryResponse:
        """Build a response from a `TimelineSummary`."""
        return cls(
            periods=[
                TimelinePeriodResponse(start=p.start, count=p.count)
                for p in summary.periods
            ],
            undated=summary.undated,
            undated_capped=summary.undated_capped,
            fields=[TimelineDateFieldResponse.from_domain(f) for f in summary.fields],
            warnings=[
                QueryWarningResponse(path=w.path, message=w.message)
                for w in summary.warnings
            ],
        )


class UndatedResponse(BaseModel):
    """A page of the matching items that have no date."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "items": [_TIMELINE_EVENT_EXAMPLE["item"]],
                    "next_cursor": "0192a1b2-3c4d-7e5f-8a9b-0c1d2e3f4a5b",
                    "warnings": [],
                }
            ]
        }
    )

    items: list[MapItemResponse] = Field(description="The oldest added first.")
    next_cursor: uuid.UUID | None = Field(
        description="Pass as `cursor` for the next page; null on the last."
    )

    warnings: list[QueryWarningResponse] = Field(
        description="Parts of the query that no longer apply."
    )

    @classmethod
    def from_result(cls, page: UndatedPage) -> UndatedResponse:
        """Build a response from an `UndatedPage`."""
        shown = ShownItems(nodes={n.id: n for n in page.nodes}, covers=page.covers)
        items = (_shown_item(shown, node.id) for node in page.nodes)
        return cls(
            items=[i for i in items if i is not None],
            next_cursor=page.next,
            warnings=[
                QueryWarningResponse(path=w.path, message=w.message)
                for w in page.warnings
            ],
        )


class MapGroupResponse(BaseModel):
    """The places in one square of the map."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "count": 1,
                    "lat": 50.27,
                    "lon": -5.05,
                    "area": {
                        "south": 50.26,
                        "west": -5.06,
                        "north": 50.28,
                        "east": -5.04,
                    },
                    "items": [
                        {
                            "id": "0192a1b2-3c4d-7e5f-8a9b-0c1d2e3f4a5b",
                            "name": "Blue plaque",
                            "type": "plaque",
                        }
                    ],
                }
            ]
        }
    )

    count: int = Field(description="How many places.")
    lat: float = Field(description="Their mean latitude.")
    lon: float = Field(description="Their mean longitude.")
    area: MapAreaSchema = Field(description="The smallest box holding them.")
    items: list[MapItemResponse] = Field(
        description="Whose they are, only when all are at one spot; at most ten."
    )


class NodeMapResponse(BaseModel):
    """Grouped places, and how many matching items have none."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "groups": [
                        {
                            "count": 3,
                            "lat": 50.27,
                            "lon": -5.05,
                            "area": {
                                "south": 50.26,
                                "west": -5.06,
                                "north": 50.28,
                                "east": -5.04,
                            },
                            "items": [],
                        }
                    ],
                    "unplaced": 8,
                    "unplaced_capped": False,
                    "warnings": [],
                }
            ]
        }
    )

    groups: list[MapGroupResponse] = Field(description="South to north, then west.")
    unplaced: int = Field(description="How many matching items have no place.")
    unplaced_capped: bool = Field(
        description="True when `unplaced` is a lower bound, not the exact count."
    )
    warnings: list[QueryWarningResponse] = Field(
        description="Parts of the query that no longer apply."
    )

    @classmethod
    def from_result(cls, result: MapNodesResult) -> NodeMapResponse:
        """Build a response from a `MapNodesResult`."""
        return cls(
            groups=[
                MapGroupResponse(
                    count=group.count,
                    lat=group.lat,
                    lon=group.lon,
                    area=MapAreaSchema.from_domain(group.area),
                    items=[
                        MapItemResponse(
                            id=node.id,
                            name=node.name,
                            type=node.type,
                            cover_thumbnail_url=result.covers.get(node.id),
                        )
                        for node_id in group.node_ids
                        if (node := result.nodes.get(node_id)) is not None
                    ],
                )
                for group in result.groups
            ],
            unplaced=result.unplaced,
            unplaced_capped=result.unplaced_capped,
            warnings=[
                QueryWarningResponse(path=w.path, message=w.message)
                for w in result.warnings
            ],
        )


class NodeSearchCountsRequest(RequestModel):
    """Request body for counting the items several condition trees match."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "queries": {
                        "everything": {"v": 1, "where": None, "sort": []},
                        "no_photo": {
                            "v": 1,
                            "where": {
                                "op": "and",
                                "children": [{"kind": "media", "mode": "none"}],
                            },
                            "sort": [],
                        },
                    }
                }
            ]
        }
    )

    queries: dict[str, dict[str, Any]] = Field(
        description=(
            "Named condition trees (`v`, an optional `where` group and `sort`), "
            + "1 to 20 of them. A name is 1 to 64 letters, digits, dots, dashes "
            + "or underscores."
        )
    )


class NodeSearchCountResponse(BaseModel):
    """The number of items one query matches."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"total": 232, "total_capped": False, "warnings": []}]
        }
    )

    total: int = Field(description="How many items match.")
    total_capped: bool = Field(
        description="True when `total` is a lower bound, not the exact count."
    )
    warnings: list[QueryWarningResponse] = Field(
        description="Parts of the query that no longer apply."
    )


class NodeSearchCountsResponse(BaseModel):
    """The match count for each named query."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "counts": {
                        "everything": {
                            "total": 1284,
                            "total_capped": False,
                            "warnings": [],
                        },
                        "no_photo": {
                            "total": 232,
                            "total_capped": False,
                            "warnings": [],
                        },
                    }
                }
            ]
        }
    )

    counts: dict[str, NodeSearchCountResponse] = Field(
        description="Each query's count, under the name it was sent with."
    )

    @classmethod
    def from_result(cls, result: dict[str, SearchCount]) -> NodeSearchCountsResponse:
        """Build a response from the counts a `SearchNodeCounts` returned."""
        return cls(
            counts={
                name: NodeSearchCountResponse(
                    total=count.total,
                    total_capped=count.capped,
                    warnings=[
                        QueryWarningResponse(path=w.path, message=w.message)
                        for w in count.warnings
                    ],
                )
                for name, count in result.items()
            }
        )


class NodeMeasureRequest(RequestModel):
    """One function over one field of the items a query matches."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"fn": "sum", "type": "film", "key": "price"},
                {
                    "fn": "sum",
                    "type": "bought-from",
                    "key": "paid",
                    "on": "connections",
                },
                {"fn": "avg", "origin": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20"},
                {"fn": "count"},
            ]
        }
    )

    fn: _Function = Field(
        description=(
            "`count`, `sum`, `avg`, `min`, `max` or `distinct`. `sum` and `avg` read "
            + "numbers, durations, ratings and money; `min` and `max` also dates; "
            + "`distinct` and `count` any of those and text, choice and yes/no "
            + "values. `count` with no field counts the items. `count` also reads "
            + "locations, and `missing` counts the items of a field's types that "
            + "hold no place."
        )
    )
    type: str | None = Field(
        None, description="Slug of the item type whose field is read, with `key`."
    )
    key: str | None = Field(None, description="The field's key on that item type.")
    origin: str | None = Field(
        None,
        description=(
            "Id of a saved field, to read every item type field copied from it "
            + "instead of naming `type` and `key`."
        ),
    )
    on: Literal["connections"] | None = Field(
        None,
        description=(
            "`connections` to read the connections that touch the matching items "
            + "(each counted once, whichever end matched) instead of the items "
            + "themselves: `type` and `key` then name a connection type and one of "
            + "its fields, and `count` with no field counts the connections. "
            + "Not with a grouping."
        ),
    )


class NodeGroupByRequest(RequestModel):
    """How to split the matching items into groups."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"by": "type"},
                {"by": "tag", "order": "count", "limit": 10},
                {"by": "field", "type": "film", "key": "format"},
                {"by": "related", "relationship": "made-by", "direction": "out"},
                {
                    "by": "field",
                    "type": "film",
                    "key": "filmed_at",
                    "part": "country",
                },
            ]
        }
    )

    by: Literal["field", "related", "tag", "type", "connection"] = Field(
        description=(
            "`field` for a text, choice, multiple-choice, yes/no or location "
            + "field (named with `type` and `key`, or `origin`), `related` for the "
            + "item at the other end of a `relationship`, `type` for the item type, "
            + "`tag` for the tags."
        )
    )
    type: str | None = Field(None, description="With `by` of field: the item type.")
    key: str | None = Field(None, description="With `by` of field: the field's key.")
    origin: str | None = Field(
        None, description="With `by` of field: the saved field, instead of `type`."
    )
    relationship: str | None = Field(
        None,
        description=(
            "With `by` of related: the slug of the relationship. An item connected "
            + "to two items is in both groups; one with no connection is unset."
        ),
    )
    part: Literal["city", "country", "region"] | None = Field(
        None,
        description=(
            "With `by` of a location field: which part of each place's address names "
            + "its group. Places without it are in the unknown group."
        ),
    )
    direction: Literal["out", "in", "any"] | None = Field(
        None,
        description=(
            "With `by` of related: `out` groups by the items this one points to, `in` "
            + "by the items pointing to it, `any` (the default) by either. A "
            + "relationship with no direction is read from either end."
        ),
    )
    order: Literal["key", "count", "measure"] = Field(
        "key",
        description=(
            "Sort the groups by their key, their number of items, or the value of "
            + "the measure at index `measure`. Groups with nothing to sort by, and "
            + "the unset group when sorting by key, come last."
        ),
    )
    measure: int | None = Field(
        None,
        ge=0,
        description="With `order` of measure: the index of a measure, not money.",
    )
    descending: bool | None = Field(
        None,
        description="High to low. Defaults to true for `count` and `measure`.",
    )
    limit: int = Field(100, ge=1, le=100, description="Most groups to list, 1 to 100.")


class NodeAggregateRequest(RequestModel):
    """Request body for aggregating fields of the items a condition tree matches."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "query": {
                        "v": 1,
                        "where": {
                            "op": "and",
                            "children": [{"kind": "type", "in": ["film"]}],
                        },
                    },
                    "measures": [
                        {"fn": "sum", "type": "film", "key": "price"},
                        {"fn": "avg", "type": "film", "key": "rating"},
                        {"fn": "count"},
                    ],
                }
            ]
        }
    )

    query: dict[str, Any] = Field(
        default_factory=lambda: {"v": 1},
        description=(
            "The condition tree to aggregate over, as for `POST /nodes/search`: "
            + "`v` and an optional `where` group. Leave it out for every item."
        ),
    )
    measures: list[NodeMeasureRequest] = Field(
        min_length=1, max_length=10, description="1 to 10 measures, answered in order."
    )
    group_by: NodeGroupByRequest | None = Field(
        None,
        description=(
            "Also give every measure within each group. An item in several groups "
            + "(a tag, a multiple-choice value) counts in each, so the groups can "
            + "add up to more than `items`."
        ),
    )


class NodeCurrencyValueResponse(BaseModel):
    """An aggregate of the amounts in one currency."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"currency": "GBP", "value": 1204.5}]}
    )

    currency: str = Field(description="The currency code the amounts are in.")
    value: float = Field(description="The aggregate of the amounts in this currency.")


class NodeMeasureResponse(BaseModel):
    """What one measure came to."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "fn": "sum",
                    "type": "film",
                    "key": "price",
                    "origin": None,
                    "value": None,
                    "currencies": [
                        {"currency": "GBP", "value": 1204.5},
                        {"currency": "USD", "value": 80},
                    ],
                },
                {
                    "fn": "avg",
                    "type": "film",
                    "key": "rating",
                    "origin": None,
                    "value": 3.75,
                    "currencies": [],
                },
            ]
        }
    )

    fn: _Function = Field(description="The function, as asked.")
    type: str | None = Field(None, description="The item type, as asked.")
    key: str | None = Field(None, description="The field's key, as asked.")
    origin: str | None = Field(None, description="The saved field, as asked.")
    value: float | int | str | None = Field(
        None,
        description=(
            "The answer: a number, or a date as text for `min` and `max` of a date "
            + "field. Null when no item had a value to read, when the field no longer "
            + "exists (see `warnings`), and for money, which is in `currencies`."
        ),
    )
    currencies: list[NodeCurrencyValueResponse] = Field(
        description=(
            "For money, one value per currency, sorted by currency code. Money is "
            + "never converted, so the currencies are never added together. Empty "
            + "for anything else, and for money when no item had an amount."
        )
    )


class NodeMeasureValueResponse(BaseModel):
    """What one measure came to within a group, in the order the measures were asked."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"value": 3.75, "currencies": []},
                {"value": None, "currencies": [{"currency": "GBP", "value": 96.5}]},
            ]
        }
    )

    value: float | int | str | None = Field(
        None, description="As `value` of the measure. Null for money."
    )
    currencies: list[NodeCurrencyValueResponse] = Field(
        description="As `currencies` of the measure."
    )

    @classmethod
    def from_domain(cls, value: MeasureValue) -> NodeMeasureValueResponse:
        """Build one from a measure's value."""
        return cls(
            value=value.value,
            currencies=[
                NodeCurrencyValueResponse(currency=c.currency, value=c.value)
                for c in value.currencies
            ],
        )


class NodeAggregateGroupResponse(BaseModel):
    """One group of the matching items."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "key": "dvd",
                    "label": "dvd",
                    "count": 12,
                    "measures": [
                        {
                            "value": None,
                            "currencies": [{"currency": "GBP", "value": 96.5}],
                        }
                    ],
                }
            ]
        }
    )

    key: str | None = Field(
        None,
        description=(
            "The tag, field value, item type slug or related item's id; null for "
            + "the items with none "
            + "(`label` says what is missing: `No tag`, `No item type`, "
            + "`Not connected`, or `Unset` for a field)."
        ),
    )
    label: str = Field(
        description="What to show for the group: the related item's name for one."
    )
    count: int = Field(description="How many items are in the group.")
    measures: list[NodeMeasureValueResponse] = Field(
        description="One entry per measure asked, in the same order."
    )


class NodeAggregateOtherResponse(BaseModel):
    """The items in the groups the `limit` left out."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "groups": 4,
                    "count": 9,
                    "measures": [
                        {
                            "value": None,
                            "currencies": [{"currency": "GBP", "value": 31}],
                        }
                    ],
                }
            ]
        }
    )

    groups: int = Field(description="How many groups were left out.")
    count: int = Field(description="Items in any of them, each counted once.")
    measures: list[NodeMeasureValueResponse] = Field(
        description="One entry per measure asked, over those items."
    )


class NodeAggregateResponse(BaseModel):
    """The aggregates of the items a query matches."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "items": 232,
                    "measures": [
                        {
                            "fn": "avg",
                            "type": "film",
                            "key": "rating",
                            "origin": None,
                            "value": 3.75,
                            "currencies": [],
                        }
                    ],
                    "warnings": [],
                }
            ]
        }
    )

    items: int = Field(description="How many items the query matches, exactly.")
    measures: list[NodeMeasureResponse] = Field(
        description="One entry per measure asked, in the same order."
    )
    warnings: list[QueryWarningResponse] = Field(
        description="Parts of the query, measures or grouping that no longer apply."
    )
    groups: list[NodeAggregateGroupResponse] | None = Field(
        None,
        description=(
            "With `group_by`, up to `limit` groups, each with its own count and "
            + "measures. Null without it."
        ),
    )
    other: NodeAggregateOtherResponse | None = Field(
        None,
        description="Present when the `limit` left groups out, covering their items.",
    )

    @classmethod
    def from_result(
        cls, asked: list[NodeMeasureRequest], result: AggregateNodesResult
    ) -> NodeAggregateResponse:
        """Build a response from what an `AggregateNodes` returned."""
        return cls(
            items=result.items,
            measures=[
                NodeMeasureResponse(
                    fn=measure.fn,
                    type=measure.type,
                    key=measure.key,
                    origin=measure.origin,
                    value=value.value,
                    currencies=[
                        NodeCurrencyValueResponse(currency=c.currency, value=c.value)
                        for c in value.currencies
                    ],
                )
                for measure, value in zip(asked, result.values, strict=True)
            ],
            warnings=[
                QueryWarningResponse(path=w.path, message=w.message)
                for w in result.warnings
            ],
            groups=None
            if result.groups is None
            else [
                NodeAggregateGroupResponse(
                    key=g.key,
                    label=g.label,
                    count=g.count,
                    measures=[
                        NodeMeasureValueResponse.from_domain(v) for v in g.values
                    ],
                )
                for g in result.groups
            ],
            other=None
            if result.other is None
            else NodeAggregateOtherResponse(
                groups=result.other.groups,
                count=result.other.count,
                measures=[
                    NodeMeasureValueResponse.from_domain(v) for v in result.other.values
                ],
            ),
        )


class NodeCountResponse(BaseModel):
    """The exact number of items matching a filter."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"count": 1234}]})

    count: int = Field(description="Matching live items, with no cap.")


class NodeTypeCountResponse(BaseModel):
    """How many of your items have an item type."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"type": "film", "count": 12}]}
    )

    type: str | None = Field(
        description="The item type's slug, or null for items with no type."
    )
    count: int = Field(description="Your live items of that type.")

    @classmethod
    def from_domain(cls, row: TypeCount) -> NodeTypeCountResponse:
        """Build a response from a `TypeCount`."""
        return cls(type=row.type, count=row.count)


class PromotedItemFieldResponse(BaseModel):
    """What promoting a per-item field onto its item type changed."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"items": 12, "node_type": NODE_TYPE_EXAMPLE}]}
    )

    items: int = Field(description="How many items the field moved off.")
    node_type: NodeTypeResponse = Field(description="The item type, with the field.")


class ItemFieldResponse(BaseModel):
    """A field individual items carry in their own overlay."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"key": "signed", "kind": "boolean", "label": "Signed copy", "count": 3}
            ]
        }
    )

    key: str = Field(description="The field's key.")
    kind: str = Field(description="The field kind, such as `text` or `number`.")
    label: str = Field(description="The most common label, or the key if none.")
    count: int = Field(description="How many of your items declare the field.")

    @classmethod
    def from_domain(cls, use: ItemFieldUse) -> ItemFieldResponse:
        """Build a response from an `ItemFieldUse`."""
        return cls(key=use.key, kind=use.kind, label=use.label, count=use.count)


HISTORY_ENTRY_EXAMPLE: dict[str, Any] = {
    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e30",
    "action": "updated",
    "subject_kind": "item",
    "subject_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
    "item_ids": ["01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10"],
    "actor_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e01",
    "via_token": False,
    "cause": "bulk",
    "run_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e31",
    "changes": {"name": {"old": "Alien", "new": "Aliens"}},
    "created_at": "2026-08-23T10:14:44.465954Z",
}


class HistoryAction(StrEnum):
    """What a history entry says happened to its subject."""

    CREATED = "created"
    UPDATED = "updated"
    DELETED = "deleted"
    RESTORED = "restored"
    ADDED = "added"
    REMOVED = "removed"
    PURGED = "purged"


class ChangeCountResponse(BaseModel):
    """How many of your items one kind of change touched, for one cause."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "action": "updated",
                    "cause": "enrichment",
                    "via_token": False,
                    "items": 12,
                }
            ]
        }
    )

    action: HistoryAction = Field(
        description="What happened: items are created, updated, deleted or restored."
    )
    cause: ChangeCause = Field(
        description="Why: an edit, an enrichment, an import, a bulk action or the "
        + "system."
    )
    via_token: bool = Field(description="Whether it was made with an access token.")
    items: int = Field(description="How many different items it touched.")

    @classmethod
    def from_domain(cls, count: ChangeCount) -> ChangeCountResponse:
        """Build a response from a `ChangeCount`."""
        return cls(
            action=HistoryAction(count.kind.partition(".")[2]),
            cause=count.cause,
            via_token=count.via_token,
            items=count.items,
        )


class HistoryEntryResponse(BaseModel):
    """One recorded change to an item or to one of its connections."""

    model_config = ConfigDict(json_schema_extra={"examples": [HISTORY_ENTRY_EXAMPLE]})

    id: uuid.UUID = Field(description="The entry's id.")
    action: HistoryAction = Field(
        description="What happened to it. Items are created, updated, deleted and "
        + "restored; connections and files added, updated and removed; types created, "
        + "updated, deleted and purged of a field's values."
    )
    subject_kind: SubjectKind = Field(
        description="An item, a connection, or a picture or file kept on one."
    )
    subject_id: uuid.UUID = Field(
        description="The item, connection or file (its media asset) changed."
    )
    item_ids: list[uuid.UUID] = Field(
        description="The items concerned: the item, or both ends of a connection "
        + "(for a file, those it is kept on)."
    )
    actor_id: uuid.UUID = Field(description="Who made the change.")
    via_token: bool = Field(description="Whether it was made with an access token.")
    cause: ChangeCause = Field(
        description="Why: an edit, an enrichment, an import, a bulk action or the "
        + "system."
    )
    run_id: uuid.UUID | None = Field(
        description="Shared by the entries of one bulk action or import; else null."
    )
    changes: dict[str, dict[str, Any]] = Field(
        description="Each changed value with what it was (`old`) and became (`new`); "
        + "a missing `old` means added and a missing `new` removed."
    )
    undoes: uuid.UUID | None = Field(
        default=None,
        description="For an undo, the entry whose changes it put back; else null.",
    )
    group_id: uuid.UUID | None = Field(
        default=None,
        description="Shared by the entries of one applied review, which can be undone "
        + "together; else null.",
    )
    created_at: datetime = Field(description="When it happened.")

    @classmethod
    def from_domain(cls, entry: HistoryEntry) -> HistoryEntryResponse:
        """Build from a history entry."""
        return cls(
            id=entry.id,
            action=HistoryAction(entry.kind.partition(".")[2]),
            subject_kind=entry.subject_kind,
            subject_id=entry.subject_id,
            item_ids=list(entry.item_ids),
            actor_id=entry.actor_id,
            via_token=entry.via_token,
            cause=entry.cause,
            run_id=entry.run_id,
            changes=entry.changes,
            undoes=entry.undoes,
            group_id=entry.group_id,
            created_at=entry.at,
        )


UNDO_REQUEST_EXAMPLE: dict[str, Any] = {"fields": ["name", "attributes.year"]}
UNDO_RESPONSE_EXAMPLE: dict[str, Any] = {
    "entry_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e30",
    "item_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
    "restored": ["name"],
    "skipped": [{"field": "attributes.year", "reason": "changed_since"}],
    "reversed": False,
}


class UndoRequest(RequestModel):
    """Which of an entry's changes to put back."""

    model_config = ConfigDict(json_schema_extra={"examples": [UNDO_REQUEST_EXAMPLE]})

    fields: list[str] | None = Field(
        default=None,
        max_length=200,
        description="Only these changed fields (as the entry names them); every "
        + "change that still stands when omitted.",
    )


class UndoSkippedResponse(BaseModel):
    """A change left alone, and why."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [UNDO_RESPONSE_EXAMPLE["skipped"][0]]}
    )

    field: str = Field(description="The changed field, as the entry names it.")
    reason: UndoSkipReason = Field(
        description="`changed_since`: it has changed again. `not_undoable`: it "
        + "cannot be set back. `not_allowed`: putting it back was refused."
    )


class UndoResponse(BaseModel):
    """What an undo put back and what it left alone."""

    model_config = ConfigDict(json_schema_extra={"examples": [UNDO_RESPONSE_EXAMPLE]})

    entry_id: uuid.UUID = Field(description="The entry that was undone.")
    item_id: uuid.UUID = Field(description="The item it changed.")
    restored: list[str] = Field(description="The fields put back.")
    skipped: list[UndoSkippedResponse] = Field(description="The fields left alone.")
    reversed: bool = Field(
        description="Whether a whole addition or removal was reversed: a connection "
        + "taken away or brought back."
    )

    @classmethod
    def from_domain(cls, outcome: UndoOutcome) -> UndoResponse:
        """Build from the outcome of an undo."""
        return cls(
            entry_id=outcome.entry_id,
            item_id=outcome.item_id,
            restored=list(outcome.restored),
            skipped=[
                UndoSkippedResponse(field=item.field, reason=item.reason)
                for item in outcome.skipped
            ],
            reversed=outcome.reversed,
        )


UNDO_RUN_EXAMPLE: dict[str, Any] = {
    "run_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e31",
    "undo_run_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e32",
    "items": [
        {
            "entry_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e30",
            "item_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
            "restored": ["tags"],
            "skipped": [],
            "reversed": False,
        }
    ],
}


class UndoBulkRunItemResponse(BaseModel):
    """What undoing a run did for one of its entries."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [UNDO_RUN_EXAMPLE["items"][0]]}
    )

    entry_id: uuid.UUID = Field(description="The entry of the run that was undone.")
    item_id: uuid.UUID = Field(
        description="The item, connection or other thing the entry was about."
    )
    restored: list[str] = Field(description="The fields put back.")
    skipped: list[UndoSkippedResponse] = Field(
        description="What was left alone. A field is named as the entry names it; an "
        + "entry that could not be undone at all is named by its kind (such as "
        + "`item.deleted`)."
    )
    reversed: bool = Field(
        description="Whether a whole addition or removal was reversed: an item or "
        + "connection brought back, or a new connection taken away."
    )


class UndoBulkRunResponse(BaseModel):
    """What undoing a whole bulk run did."""

    model_config = ConfigDict(json_schema_extra={"examples": [UNDO_RUN_EXAMPLE]})

    run_id: uuid.UUID = Field(description="The run that was undone.")
    undo_run_id: uuid.UUID = Field(
        description="Shared by the entries the undo wrote; a run of its own."
    )
    items: list[UndoBulkRunItemResponse] = Field(
        description="One per entry of the run, newest first."
    )

    @classmethod
    def from_domain(cls, outcome: UndoRunOutcome) -> UndoBulkRunResponse:
        """Build from the outcome of undoing a run."""
        return cls(
            run_id=outcome.run_id,
            undo_run_id=outcome.undo_run_id,
            items=[
                UndoBulkRunItemResponse(
                    entry_id=item.entry_id,
                    item_id=item.subject_id,
                    restored=list(item.restored),
                    skipped=[
                        UndoSkippedResponse(field=s.field, reason=s.reason)
                        for s in item.skipped
                    ],
                    reversed=item.reversed,
                )
                for item in outcome.items
            ],
        )
