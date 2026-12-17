import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.graph.adapters.api.node.schemas import QueryWarningResponse
from app.modules.graph.application.create_edge import CreateEdgeCommand
from app.modules.graph.application.create_edges import CreateEdgesCommand
from app.modules.graph.application.update_edge import UpdateEdgeCommand
from app.platform.request_model import RequestModel

if TYPE_CHECKING:
    from app.modules.graph.application.list_deleted_edges import (
        ConnectionEnd,
        DeletedEdge,
    )
    from app.modules.graph.application.search_edges import SearchEdgesResult
    from app.modules.graph.domain.edge import Edge

_EDGE_EXAMPLE: dict[str, Any] = {
    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e11",
    "source_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
    "target_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e12",
    "type": "directed-by",
    "attributes": {},
    "created_at": "2026-08-23T10:14:44.465954Z",
    "updated_at": "2026-08-23T10:14:44.465954Z",
}


class CreateEdgeRequest(RequestModel):
    """Request body for creating an edge between two node."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "source_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
                    "target_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e12",
                    "type": "directed-by",
                    "attributes": {},
                }
            ]
        }
    )

    source_id: uuid.UUID = Field(description="The item the connection starts from.")
    target_id: uuid.UUID = Field(description="The item it goes to.")
    type: str = Field(description="The slug of its connection type.")
    attributes: dict[str, Any] = Field(
        description="Its field values, keyed by field key.", default_factory=dict
    )

    def to_command(self) -> CreateEdgeCommand:
        """Convert this request into a `CreateEdgeCommand`."""
        return CreateEdgeCommand(
            source_id=self.source_id,
            target_id=self.target_id,
            type=self.type,
            attributes=self.attributes,
        )


_REVERSE_DESCRIPTION = (
    "Run each connection from its target to `source_id`, not from it."
)


class CreateEdgesRequest(RequestModel):
    """Request body for connecting one source to several targets at once.

    Attributes apply to every edge, and `attributes_by_target` adds values for one
    target's edge over them. A target already connected to the source
    by an edge of the same type is skipped, not duplicated, unless `again` is set.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "source_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
                    "target_ids": [
                        "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e12",
                        "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e13",
                    ],
                    "type": "pictured-with",
                    "attributes": {},
                }
            ]
        }
    )

    source_id: uuid.UUID = Field(description="The item the connections start from.")
    target_ids: list[uuid.UUID] = Field(description="The items they go to.")
    type: str = Field(description="The slug of their connection type.")
    attributes: dict[str, Any] = Field(
        description="Field values given to every new connection.", default_factory=dict
    )
    attributes_by_target: dict[uuid.UUID, dict[str, Any]] = Field(
        description="Field values for one target's connection, added over the shared "
        + "ones. Targets not listed get only the shared values.",
        default_factory=dict,
    )
    reverse: bool = Field(
        default=False,
        description=_REVERSE_DESCRIPTION,
    )

    again: bool = Field(
        description=(
            "Connect a target that is already connected once more, each connection "
            + "with its own details."
        ),
        default=False,
    )

    def to_command(self) -> CreateEdgesCommand:
        """Convert this request into a `CreateEdgesCommand`."""
        return CreateEdgesCommand(
            source_id=self.source_id,
            target_ids=self.target_ids,
            type=self.type,
            attributes=self.attributes,
            attributes_by_target=self.attributes_by_target,
            reverse=self.reverse,
            again=self.again,
        )


class UpdateEdgeRequest(RequestModel):
    """Request body for updating an edge. Omitted fields are left unchanged."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"attributes": {"since": "1979"}}]}
    )

    attributes: dict[str, Any] | None = Field(
        description="Its field values, keyed by field key; replaces them all.",
        default=None,
    )

    def to_command(self, edge_id: uuid.UUID) -> UpdateEdgeCommand:
        """Convert this request into an `UpdateEdgeCommand` for `edge_id`."""
        return UpdateEdgeCommand(edge_id=edge_id, attributes=self.attributes)


class EdgeResponse(BaseModel):
    """An edge as returned by the API."""

    model_config = ConfigDict(json_schema_extra={"examples": [_EDGE_EXAMPLE]})

    id: uuid.UUID = Field(description="The connection's id.")
    source_id: uuid.UUID = Field(description="The item it starts from.")
    target_id: uuid.UUID = Field(description="The item it goes to.")
    type: str = Field(description="The slug of its connection type.")
    attributes: dict[str, Any] = Field(
        description="Its field values, keyed by field key."
    )
    created_at: datetime = Field(description="When it was created.")
    updated_at: datetime = Field(description="When it last changed.")

    @classmethod
    def from_domain(cls, edge: Edge) -> EdgeResponse:
        """Build a response from a domain `Edge`."""
        return cls(
            id=edge.id,
            source_id=edge.source_id,
            target_id=edge.target_id,
            type=edge.type,
            attributes=edge.attributes,
            created_at=edge.created_at,
            updated_at=edge.updated_at,
        )


class CreateEdgesResponse(BaseModel):
    """Edges created, and targets skipped because a matching edge already existed."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "created": [_EDGE_EXAMPLE],
                    "skipped": ["01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e13"],
                }
            ]
        }
    )

    created: list[EdgeResponse] = Field(description="The connections made.")
    skipped: list[uuid.UUID] = Field(
        description="Targets left alone because they were already connected."
    )


class ConnectionEndResponse(BaseModel):
    """The item at one end of a removed connection."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
                    "name": "Alien",
                    "deleted": False,
                }
            ]
        }
    )

    id: uuid.UUID = Field(description="The item's id.")
    name: str | None = Field(
        description="Its name; null if it no longer exists or you cannot see it."
    )
    deleted: bool = Field(
        description="Whether it is deleted, so must be restored before the connection."
    )

    @classmethod
    def from_domain(cls, end: ConnectionEnd) -> ConnectionEndResponse:
        """Build the response from the use case's answer."""
        return cls(id=end.id, name=end.name, deleted=end.deleted)


class DeletedEdgeResponse(BaseModel):
    """A removed connection as listed in Recently deleted."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e11",
                    "type": "bought-from",
                    "source": {
                        "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10",
                        "name": "Alien",
                        "deleted": False,
                    },
                    "target": {
                        "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e12",
                        "name": "Corner shop",
                        "deleted": False,
                    },
                    "attributes": {},
                    "deleted_at": "2026-10-25T09:30:12.104233Z",
                }
            ]
        }
    )

    id: uuid.UUID = Field(description="The connection's id.")
    type: str = Field(description="The slug of its connection type.")
    source: ConnectionEndResponse = Field(description="The item it went from.")
    target: ConnectionEndResponse = Field(description="The item it went to.")
    attributes: dict[str, Any] = Field(description="The details recorded on it.")
    deleted_at: datetime = Field(description="When it was removed.")

    @classmethod
    def from_domain(cls, removed: DeletedEdge) -> DeletedEdgeResponse:
        """Build the response from the use case's answer."""
        edge = removed.edge
        return cls(
            id=edge.id,
            type=edge.type,
            source=ConnectionEndResponse.from_domain(removed.source),
            target=ConnectionEndResponse.from_domain(removed.target),
            attributes=edge.attributes,
            deleted_at=edge.deleted_at or edge.updated_at,
        )


_EDGE_QUERY = (
    "The condition tree, as for `POST /nodes/search`, of fields of connection types."
)


class EdgeSearchRequest(RequestModel):
    """Request body for searching connections with a condition tree."""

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
                                    "type": "directed-by",
                                    "key": "credit",
                                    "op": "~",
                                    "value": "story",
                                }
                            ],
                        },
                        "sort": [{"by": "created", "dir": "desc"}],
                    },
                    "limit": 50,
                }
            ]
        }
    )

    query: dict[str, Any] = Field(description=_EDGE_QUERY)
    limit: int = Field(
        description="Most connections to return on this page.",
        default=50,
        ge=1,
        le=200,
        strict=True,
    )
    cursor: str | None = Field(
        default=None, description="The `next_cursor` of the previous page."
    )
    node_id: uuid.UUID | None = Field(
        default=None,
        description="Keep connections to or from the item with this id.",
    )


class EdgeSearchResponse(BaseModel):
    """One page of connection search results."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "items": [_EDGE_EXAMPLE],
                    "total": 1,
                    "total_capped": False,
                    "next_cursor": None,
                    "warnings": [],
                }
            ]
        }
    )

    items: list[EdgeResponse] = Field(description="This page of matching connections.")
    total: int = Field(description="How many connections match.")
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
    def from_result(cls, result: SearchEdgesResult) -> EdgeSearchResponse:
        """Build a response from a `SearchEdgesResult`."""
        return cls(
            items=[EdgeResponse.from_domain(edge) for edge in result.edges],
            total=result.total,
            total_capped=result.total_capped,
            next_cursor=result.next_cursor,
            warnings=[
                QueryWarningResponse(path=w.path, message=w.message)
                for w in result.warnings
            ],
        )
