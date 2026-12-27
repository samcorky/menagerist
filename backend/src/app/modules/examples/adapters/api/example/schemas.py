import uuid
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.examples.application.install_example_pack import installation_counts
from app.modules.transfer.adapters.api.plan_schemas import (
    PlanBlockerResponse,
    PlannedEntityResponse,
    blockers_from_domain,
    entities_from_domain,
)

if TYPE_CHECKING:
    from app.modules.examples.application.install_example_pack import InstallResult
    from app.modules.examples.application.list_example_entities import ExampleEntities
    from app.modules.examples.application.list_example_packs import ExamplePackStatus
    from app.modules.examples.application.uninstall_example_pack import UninstallResult
    from app.modules.examples.domain.pack import PackCounts, PackSummary
    from app.modules.transfer.application.removal import KeptEntity
    from app.modules.transfer.domain.plan import Plan

_COUNTS_EXAMPLE: dict[str, Any] = {
    "presets": 1,
    "relationship_types": 2,
    "item_types": 3,
    "items": 12,
    "connections": 14,
    "collections": 2,
    "views": 2,
}
_ADOPTED_EXAMPLE: dict[str, Any] = {
    "presets": 0,
    "relationship_types": 0,
    "item_types": 1,
    "items": 1,
    "connections": 0,
    "collections": 0,
    "views": 0,
}
_KEPT_EXAMPLE: dict[str, Any] = {
    "kind": "item",
    "label": "Blue (my copy)",
    "reason": "edited",
}


class PackCountsResponse(BaseModel):
    """How many of each thing an example set contains."""

    model_config = ConfigDict(json_schema_extra={"examples": [_COUNTS_EXAMPLE]})

    presets: int = Field(description="Saved fields.")
    relationship_types: int = Field(description="Connection types.")
    item_types: int = Field(description="Item types.")
    items: int = Field(description="Items.")
    connections: int = Field(description="Connections between items.")
    collections: int = Field(description="Collections.")
    views: int = Field(description="Saved views of Explore.")

    @classmethod
    def from_domain(cls, counts: PackCounts) -> PackCountsResponse:
        """Build from the domain counts."""
        return cls(
            presets=counts.presets,
            relationship_types=counts.relationship_types,
            item_types=counts.item_types,
            items=counts.items,
            connections=counts.connections,
            collections=counts.collections,
            views=counts.views,
        )


class InstallationStatus(StrEnum):
    """Where an installation is in its life."""

    INSTALLING = "installing"
    INSTALLED = "installed"
    REMOVED = "removed"
    FAILED = "failed"


class InstallationResponse(BaseModel):
    """An example set that is installed on this server."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "status": "installed",
                    "installed_at": "2026-10-06T10:14:44.465954Z",
                    "counts": _COUNTS_EXAMPLE,
                }
            ]
        }
    )

    status: InstallationStatus
    installed_at: datetime | None = Field(
        description="When the set was added; null while it is still being added."
    )
    counts: PackCountsResponse


class PackRefResponse(BaseModel):
    """A short reference to another example set."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"id": "games", "name": "Video games"}]}
    )

    id: str = Field(description="The example set's id.")
    name: str = Field(description="Its name.")

    @classmethod
    def from_summary(cls, summary: PackSummary) -> PackRefResponse:
        """Build from a catalogue summary."""
        return cls(id=summary.id, name=summary.name)


class ExamplePackResponse(BaseModel):
    """A shipped example set and whether it is installed."""

    # Every list is always sent, so the response schema marks it required.
    model_config = ConfigDict(
        json_schema_serialization_defaults_required=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "vinyl",
                    "name": "Vinyl and signed items",
                    "description": "Records, artists and signings.",
                    "counts": _COUNTS_EXAMPLE,
                    "requires": [],
                    "required_by": [{"id": "vinyl-extras", "name": "Vinyl extras"}],
                    "links_with": [],
                    "installation": {
                        "status": "installed",
                        "installed_at": "2026-10-06T10:14:44.465954Z",
                        "counts": _COUNTS_EXAMPLE,
                    },
                }
            ]
        },
    )

    id: str = Field(description="The example set's id.")
    name: str = Field(description="Its name.")
    description: str = Field(description="What it contains, for a person to read.")
    counts: PackCountsResponse
    requires: list[PackRefResponse] = Field(
        default=[], description="Sets this one needs added first."
    )
    required_by: list[PackRefResponse] = Field(
        default=[],
        description=(
            "Added or half-added sets that need this one; they block its removal."
        ),
    )
    links_with: list[PackRefResponse] = Field(
        default=[],
        description=(
            "Sets this one connects to automatically when both are added. "
            + "They never block adding or removing."
        ),
    )
    installation: InstallationResponse | None = Field(
        description="Its installation on this server; null if not added."
    )

    @classmethod
    def from_status(cls, status: ExamplePackStatus) -> ExamplePackResponse:
        """Build from a list-query result."""
        installation = status.installation
        return cls(
            id=status.summary.id,
            name=status.summary.name,
            description=status.summary.description,
            counts=PackCountsResponse.from_domain(status.summary.counts),
            requires=[PackRefResponse.from_summary(r) for r in status.requires],
            required_by=[PackRefResponse.from_summary(r) for r in status.required_by],
            links_with=[PackRefResponse.from_summary(r) for r in status.links_with],
            installation=None
            if installation is None
            else InstallationResponse(
                status=InstallationStatus(installation.status.value),
                installed_at=installation.installed_at,
                counts=PackCountsResponse.from_domain(
                    installation_counts(installation)
                ),
            ),
        )


class InstallResultResponse(BaseModel):
    """What adding an example set created, and what it took back."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "pack_id": "vinyl",
                    "created": _COUNTS_EXAMPLE,
                    "adopted": _ADOPTED_EXAMPLE,
                    "linked": 0,
                }
            ]
        }
    )

    pack_id: str = Field(description="The example set added.")
    created: PackCountsResponse
    adopted: PackCountsResponse
    linked: int = Field(
        default=0,
        description=(
            "Connections to other added sets that were made because of this "
            + "install, in either set."
        ),
    )

    @classmethod
    def from_domain(cls, result: InstallResult) -> InstallResultResponse:
        """Build from the install result."""
        return cls(
            pack_id=result.pack_id,
            created=PackCountsResponse.from_domain(result.created),
            adopted=PackCountsResponse.from_domain(result.adopted),
            linked=result.linked,
        )


PLAN_EXAMPLE: dict[str, Any] = {
    "pack_id": "vinyl",
    "ready": True,
    "blockers": [],
    "entities": [
        {
            "kind": "item_type",
            "ref": "album",
            "label": "Album",
            "action": "create",
            "changed": [],
            "kept": [],
            "deleted": False,
            "reason": None,
        },
        {
            "kind": "item",
            "ref": "blue",
            "label": "Blue",
            "action": "unchanged",
            "changed": [],
            "kept": [],
            "deleted": False,
            "reason": "Kept from an earlier install, and taken back as it is.",
        },
    ],
}


class InstallPlanResponse(BaseModel):
    """What adding an example set would do, worked out without changing anything."""

    model_config = ConfigDict(json_schema_extra={"examples": [PLAN_EXAMPLE]})

    pack_id: str = Field(description="The example set planned.")
    ready: bool = Field(description="Whether adding the set would go ahead.")
    blockers: list[PlanBlockerResponse] = Field(
        description="Problems with the whole set that stop it being added."
    )
    entities: list[PlannedEntityResponse] = Field(
        description="Every entity of the set, in the order adding makes them."
    )

    @classmethod
    def from_domain(cls, plan: Plan) -> InstallPlanResponse:
        """Build from the plan's report."""
        return cls(
            pack_id=plan.bundle_id,
            ready=plan.ready,
            blockers=blockers_from_domain(plan),
            entities=entities_from_domain(plan),
        )


class KeptEntityResponse(BaseModel):
    """Something removal left in place, and why."""

    model_config = ConfigDict(json_schema_extra={"examples": [_KEPT_EXAMPLE]})

    kind: str = Field(description="What sort of thing was kept, such as `item`.")
    label: str = Field(description="Its name.")
    reason: str = Field(description="Why it was kept.")

    @classmethod
    def from_domain(cls, kept: KeptEntity) -> KeptEntityResponse:
        """Build from a kept entity."""
        return cls(kind=kept.kind.value, label=kept.label, reason=kept.reason)


class UninstallResultResponse(BaseModel):
    """What removing an example set did."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "pack_id": "vinyl",
                    "removed": _COUNTS_EXAMPLE,
                    "kept": [_KEPT_EXAMPLE],
                }
            ]
        }
    )

    pack_id: str = Field(description="The example set removed.")
    removed: PackCountsResponse
    kept: list[KeptEntityResponse] = Field(
        description="What was left in place, and why."
    )

    @classmethod
    def from_domain(cls, result: UninstallResult) -> UninstallResultResponse:
        """Build from the uninstall result."""
        return cls(
            pack_id=result.pack_id,
            removed=PackCountsResponse.from_domain(result.removed),
            kept=[KeptEntityResponse.from_domain(k) for k in result.kept],
        )


class ExampleEntitiesResponse(BaseModel):
    """The items, item types and collections that example sets currently own."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "item_ids": ["0198f1c2-7b1e-7c3a-9d4e-2f6a8b0c1d23"],
                    "item_type_ids": ["0198f1c2-7b1e-7c3a-9d4e-2f6a8b0c1d24"],
                    "collection_ids": ["0198f1c2-7b1e-7c3a-9d4e-2f6a8b0c1d25"],
                }
            ]
        }
    )

    item_ids: list[uuid.UUID] = Field(description="Items that example sets own.")
    item_type_ids: list[uuid.UUID] = Field(
        description="Item types that example sets own."
    )
    collection_ids: list[uuid.UUID] = Field(
        description="Collections that example sets own."
    )

    @classmethod
    def from_domain(cls, entities: ExampleEntities) -> ExampleEntitiesResponse:
        """Build from the list-entities query result."""
        return cls(
            item_ids=entities.item_ids,
            item_type_ids=entities.item_type_ids,
            collection_ids=entities.collection_ids,
        )
