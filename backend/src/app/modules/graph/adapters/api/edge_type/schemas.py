import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.graph.application.create_edge_type import CreateEdgeTypeCommand
from app.modules.graph.application.update_edge_type import UpdateEdgeTypeCommand
from app.platform.request_model import RequestModel

if TYPE_CHECKING:
    from app.modules.graph.domain.edge_type import EdgeType


HOLDER_DESCRIPTION = (
    "Which end holds the other, for an item's contents and path: `source` (the "
    + "source contains the target, as Contains), `target` (the target contains "
    + "the source, as Located in) or `none`. Needs a direction."
)


SOURCE_TYPES_DESCRIPTION = (
    "The item types allowed at the source end, as slugs. Empty allows any item."
)
TARGET_TYPES_DESCRIPTION = (
    "The item types allowed at the target end, as slugs. Empty allows any item."
)


PARENT_DESCRIPTION = (
    "The slug of the connection type this one is a subtype of; one level only."
)


class CreateEdgeTypeRequest(RequestModel):
    """Request body for POST /edge-type."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "slug": "directed-by",
                    "label": "Directed by",
                    "reverse_label": "Directed",
                    "description": "Links a film to its director.",
                    "directional": True,
                    "holder": "none",
                }
            ]
        }
    )

    slug: str = Field(
        description="Its short name, unique among yours; connections refer to it."
    )
    label: str = Field(description="Its name, read from the source item.")
    reverse_label: str | None = Field(
        description="Its name read from the target item, such as `owned by`.",
        default=None,
    )
    description: str | None = Field(description="Free text about it.", default=None)
    directional: bool = Field(
        description="Whether the connection has a direction.", default=True
    )
    holder: Literal["source", "target", "none"] = Field(
        description=HOLDER_DESCRIPTION, default="none"
    )
    source_types: list[str] = Field(
        description=SOURCE_TYPES_DESCRIPTION, default_factory=list, max_length=50
    )
    target_types: list[str] = Field(
        description=TARGET_TYPES_DESCRIPTION, default_factory=list, max_length=50
    )
    attributes_schema: dict[str, Any] | None = Field(
        description="Its fields, as a JSON Schema.", default=None
    )

    parent: str | None = Field(description=PARENT_DESCRIPTION, default=None)

    def to_command(self) -> CreateEdgeTypeCommand:
        """Convert to the application-layer command."""
        return CreateEdgeTypeCommand(
            slug=self.slug,
            label=self.label,
            reverse_label=self.reverse_label,
            description=self.description,
            directional=self.directional,
            holder=self.holder,
            source_types=tuple(self.source_types),
            target_types=tuple(self.target_types),
            attributes_schema=self.attributes_schema,
            parent=self.parent,
        )


class UpdateEdgeTypeRequest(RequestModel):
    """Request body for PATCH /edge-type/{id}."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"label": "Directed by", "directional": False}]}
    )

    slug: str | None = Field(
        description=(
            "A new slug. Connections, subtypes and saved searches that named the "
            + "old one are changed with it."
        ),
        default=None,
        max_length=100,
    )
    label: str | None = Field(
        description="Its name, read from the source item.", default=None
    )
    reverse_label: str | None = Field(
        description="Its name read from the target item.", default=None
    )
    description: str | None = Field(description="Free text about it.", default=None)
    directional: bool | None = Field(
        description="Whether the connection has a direction.", default=None
    )
    holder: Literal["source", "target", "none"] | None = Field(
        description=HOLDER_DESCRIPTION, default=None
    )
    source_types: list[str] | None = Field(
        description=SOURCE_TYPES_DESCRIPTION + " Replaces the list; empty removes it.",
        default=None,
        max_length=50,
    )
    target_types: list[str] | None = Field(
        description=TARGET_TYPES_DESCRIPTION + " Replaces the list; empty removes it.",
        default=None,
        max_length=50,
    )
    attributes_schema: dict[str, Any] | None = Field(
        description="Its fields, as a JSON Schema; replaces them all.", default=None
    )

    parent: str | None = Field(
        description=PARENT_DESCRIPTION + " Null removes it; leave out to keep it.",
        default=None,
    )

    def to_command(self, edge_type_id: uuid.UUID) -> UpdateEdgeTypeCommand:
        """Convert to the application-layer command."""
        return UpdateEdgeTypeCommand(
            edge_type_id=edge_type_id,
            slug=self.slug,
            label=self.label,
            reverse_label=self.reverse_label,
            description=self.description,
            directional=self.directional,
            holder=self.holder,
            source_types=None
            if self.source_types is None
            else tuple(self.source_types),
            target_types=None
            if self.target_types is None
            else tuple(self.target_types),
            attributes_schema=self.attributes_schema,
            parent=self.parent,
            clear_parent="parent" in self.model_fields_set and self.parent is None,
        )


class EdgeTypeResponse(BaseModel):
    """Response shape for a single edge type."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e40",
                    "slug": "directed-by",
                    "label": "Directed by",
                    "reverse_label": "Directed",
                    "description": "Links a film to its director.",
                    "directional": True,
                    "holder": "none",
                    "parent": None,
                    "source_types": ["film"],
                    "target_types": ["person"],
                    "attributes_schema": {"type": "object"},
                    "effective_schema": {"type": "object"},
                    "effective_source_types": ["film"],
                    "effective_target_types": ["person"],
                    "created_at": "2026-08-23T10:14:44.465954Z",
                    "updated_at": "2026-08-23T10:14:44.465954Z",
                }
            ]
        }
    )

    id: uuid.UUID = Field(description="The connection type's id.")
    slug: str = Field(description="Its short name; connections refer to it.")
    label: str = Field(description="Its name, read from the source item.")
    reverse_label: str | None = Field(
        description="Its name read from the target item; null if the same."
    )
    description: str | None = Field(description="Free text about it.")
    directional: bool = Field(description="Whether the connection has a direction.")
    holder: Literal["source", "target", "none"] = Field(description=HOLDER_DESCRIPTION)
    source_types: list[str] = Field(description=SOURCE_TYPES_DESCRIPTION)
    target_types: list[str] = Field(description=TARGET_TYPES_DESCRIPTION)
    attributes_schema: dict[str, Any] | None = Field(
        description="Its fields, as a JSON Schema."
    )
    parent: str | None = Field(default=None, description=PARENT_DESCRIPTION)
    effective_schema: dict[str, Any] | None = Field(
        default=None,
        description="The fields a connection of it has: its parent's, then its own.",
    )
    effective_source_types: list[str] = Field(
        description="The limit at the source end: its own, or else its parent's.",
    )
    effective_target_types: list[str] = Field(
        description="The limit at the target end: its own, or else its parent's.",
    )
    created_at: datetime = Field(description="When it was created.")
    updated_at: datetime = Field(description="When it last changed.")

    @classmethod
    def from_domain(cls, edge_type: EdgeType) -> EdgeTypeResponse:
        """Build from a domain EdgeType."""
        return cls(
            id=edge_type.id,
            slug=str(edge_type.slug),
            label=edge_type.label,
            reverse_label=edge_type.reverse_label,
            description=edge_type.description,
            directional=edge_type.directional,
            holder=edge_type.holder,
            source_types=list(edge_type.source_types),
            target_types=list(edge_type.target_types),
            attributes_schema=edge_type.attributes_schema,
            parent=edge_type.parent,
            effective_schema=edge_type.attributes_schema
            if edge_type.effective_schema is None
            else edge_type.effective_schema,
            effective_source_types=list(
                edge_type.source_types
                if edge_type.effective_source_types is None
                else edge_type.effective_source_types
            ),
            effective_target_types=list(
                edge_type.target_types
                if edge_type.effective_target_types is None
                else edge_type.effective_target_types
            ),
            created_at=edge_type.created_at,
            updated_at=edge_type.updated_at,
        )
