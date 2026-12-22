"""What the collection findings' routes answer."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.enrichment.domain.collection_finding import (
    CollectionFinding,
    CollectionFindingKind,
    MissingRecord,
)

_ID = "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20"
_MISSING_EXAMPLE: dict[str, Any] = {
    "external_id": "OL893415W",
    "title": "Children of Dune",
    "details": ["Frank Herbert, 1976"],
    "image": None,
    "url": "https://openlibrary.org/works/OL893415W",
}
FINDING_EXAMPLE: dict[str, Any] = {
    "id": _ID,
    "kind": "gap",
    "provider": "open_library",
    "hub_kind": "author",
    "hub_id": "OL79034A",
    "hub_title": "Frank Herbert",
    "group_label": "Books",
    "work_kind": "book",
    "have": 2,
    "total": 6,
    "at_least": False,
    "missing": [_MISSING_EXAMPLE],
    "owned_item_ids": [_ID],
    "dismissed_at": None,
    "item_id": None,
    "created_at": "2026-12-20T12:00:00Z",
    "updated_at": "2026-12-22T12:00:00Z",
}


class MissingRecordResponse(BaseModel):
    """A record of a source that the person does not have."""

    model_config = ConfigDict(json_schema_extra={"examples": [_MISSING_EXAMPLE]})

    external_id: str = Field(description="The source's id for the record.")
    title: str = Field(description="The record's title.")
    details: list[str] = Field(description="Short lines under the title.")
    image: str | None = Field(
        default=None, description="The source's reference to a picture, or null."
    )
    url: str | None = Field(
        default=None, description="The record's page at the source, or null."
    )

    @classmethod
    def from_domain(cls, record: MissingRecord) -> MissingRecordResponse:
        """Word one missing record."""
        return cls(
            external_id=record.external_id,
            title=record.title,
            details=list(record.details),
            image=record.image,
            url=record.url,
        )


class CollectionFindingResponse(BaseModel):
    """What a scan found: the person has some of a hub's works but not all."""

    model_config = ConfigDict(json_schema_extra={"examples": [FINDING_EXAMPLE]})

    id: uuid.UUID = Field(description="The finding's id.")
    kind: CollectionFindingKind = Field(
        description="What it says: a gap in a hub's works, or people the person has "
        + "who appear in one of their items without a connection to it."
    )
    provider: str = Field(description="Key of the source.")
    hub_kind: str = Field(
        description="Kind of the record the works belong to, such as a collection "
        + "or an author."
    )
    hub_id: str = Field(description="The source's id for that record.")
    hub_title: str = Field(description="Its name, such as the author's.")
    group_label: str = Field(description="What the works are called, such as Books.")
    work_kind: str = Field(description="Kind of the works at the source.")
    have: int = Field(description="How many of the works the person has.")
    total: int = Field(description="How many the source lists.")
    at_least: bool = Field(
        description="Whether the source may have more than it lists, so the total "
        + "is a lower bound."
    )
    missing: list[MissingRecordResponse] = Field(
        description="Works the person does not have, as many as are kept."
    )
    owned_item_ids: list[uuid.UUID] = Field(
        description="The person's items that are among the works."
    )
    dismissed_at: datetime | None = Field(
        default=None, description="When it was set aside, or null."
    )
    item_id: uuid.UUID | None = Field(
        default=None,
        description="For a connection, the item the people appear in; otherwise null.",
    )
    created_at: datetime = Field(description="When a scan first found it.")
    updated_at: datetime = Field(description="When a scan last refreshed it.")

    @classmethod
    def from_domain(cls, finding: CollectionFinding) -> CollectionFindingResponse:
        """Word one finding."""
        return cls(
            id=finding.id,
            kind=finding.kind,
            provider=finding.provider,
            hub_kind=finding.hub_kind,
            hub_id=finding.hub_id,
            hub_title=finding.hub_title,
            group_label=finding.group_label,
            work_kind=finding.work_kind,
            have=finding.have,
            total=finding.total,
            at_least=finding.at_least,
            missing=[MissingRecordResponse.from_domain(m) for m in finding.missing],
            owned_item_ids=list(finding.owned_item_ids),
            dismissed_at=finding.dismissed_at,
            item_id=finding.item_id,
            created_at=finding.created_at,
            updated_at=finding.updated_at,
        )
