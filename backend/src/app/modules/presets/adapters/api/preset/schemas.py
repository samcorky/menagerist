import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.presets.application.create_preset import CreatePresetCommand
from app.modules.presets.application.update_preset import UpdatePresetCommand
from app.modules.presets.domain.preset_history import (
    PresetAction,
    PresetCause,
    PresetHistoryEntry,
)
from app.platform.request_model import RequestModel
from app.shared_kernel.undo import SkipReason

if TYPE_CHECKING:
    from app.modules.presets.application.undo_preset_change import PresetUndoOutcome
    from app.modules.presets.domain.preset import Preset

_PRESET_EXAMPLE: dict[str, Any] = {
    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e30",
    "kind": "field",
    "label": "Condition",
    "description": None,
    "definition": {
        "property": {
            "title": "Condition",
            "type": "string",
            "enum": ["Mint", "Near Mint", "VG+"],
            "x-menagerist": {"kind": "choice"},
        }
    },
    "version": 1,
    "created_at": "2026-08-23T10:14:44.465954Z",
    "updated_at": "2026-08-23T10:14:44.465954Z",
}

_CREATE_PRESET_EXAMPLE: dict[str, Any] = {
    "kind": "field",
    "label": "Condition",
    "description": None,
    "definition": {
        "property": {
            "title": "Condition",
            "type": "string",
            "enum": ["Mint", "Near Mint", "VG+"],
            "x-menagerist": {"kind": "choice"},
        }
    },
}


class CreatePresetRequest(RequestModel):
    """Request body for saving a new preset."""

    model_config = ConfigDict(json_schema_extra={"examples": [_CREATE_PRESET_EXAMPLE]})

    kind: str = Field(
        description="What it saves: `field`, `field_set`, `choice_list` or `unit_list`."
    )
    label: str = Field(description="Its name.")
    description: str | None = Field(description="Free text about it.", default=None)
    definition: dict[str, Any] = Field(
        description="What is saved; for a `field`, its JSON Schema under `property`.",
        default_factory=dict,
    )

    def to_command(self) -> CreatePresetCommand:
        """Convert this request into a `CreatePresetCommand`."""
        return CreatePresetCommand(
            kind=self.kind,
            label=self.label,
            description=self.description,
            definition=self.definition,
        )


class UpdatePresetRequest(RequestModel):
    """Request body for updating a preset. Omitted fields are left unchanged.

    Setting `definition` bumps the preset's `version`.
    """

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"label": "Condition (graded)"}]}
    )

    label: str | None = Field(description="Its name.", default=None)
    description: str | None = Field(description="Free text about it.", default=None)
    definition: dict[str, Any] | None = Field(
        description="What is saved; a change bumps `version`.", default=None
    )

    def to_command(self, preset_id: uuid.UUID) -> UpdatePresetCommand:
        """Convert this request into an `UpdatePresetCommand` for `preset_id`."""
        return UpdatePresetCommand(
            preset_id=preset_id,
            label=self.label,
            description=self.description,
            definition=self.definition,
        )


class PresetResponse(BaseModel):
    """A preset as returned by the API."""

    model_config = ConfigDict(json_schema_extra={"examples": [_PRESET_EXAMPLE]})

    id: uuid.UUID = Field(description="The saved field's id.")
    kind: str = Field(
        description="What it saves: `field`, `field_set`, `choice_list` or `unit_list`."
    )
    label: str = Field(description="Its name.")
    description: str | None = Field(description="Free text about it.", default=None)
    definition: dict[str, Any] = Field(
        description="What is saved; for a `field`, its JSON Schema under `property`."
    )
    version: int = Field(description="Goes up by one each time the settings change.")
    created_at: datetime = Field(description="When it was created.")
    updated_at: datetime = Field(description="When it last changed.")

    @classmethod
    def from_domain(cls, preset: Preset) -> PresetResponse:
        """Build a response from a domain `Preset`."""
        return cls(
            id=preset.id,
            kind=preset.kind,
            label=preset.label,
            description=preset.description,
            definition=preset.definition,
            version=preset.version,
            created_at=preset.created_at,
            updated_at=preset.updated_at,
        )


class PresetHistoryEntryResponse(BaseModel):
    """One recorded change to a saved field, field group or saved list."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e31",
                    "action": "updated",
                    "actor_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e01",
                    "via_token": False,
                    "cause": "edit",
                    "changes": {
                        "label": {"old": "Condition", "new": "Condition grade"}
                    },
                    "created_at": "2026-12-23T10:00:00Z",
                }
            ]
        }
    )

    id: uuid.UUID = Field(description="The entry's id.")
    action: PresetAction = Field(
        description="What happened: created, updated (including a new version of its "
        + "definition) or deleted."
    )
    actor_id: uuid.UUID = Field(description="Who made the change.")
    via_token: bool = Field(description="Whether it was made with an access token.")
    cause: PresetCause = Field(
        description="Why: an edit, or an import of saved fields."
    )
    changes: dict[str, dict[str, Any]] = Field(
        description="Each changed value with what it was (`old`) and became (`new`); "
        + "a missing `old` means added and a missing `new` removed."
    )
    undoes: uuid.UUID | None = Field(
        default=None,
        description="The entry this one puts back, when it is an undo.",
    )
    created_at: datetime = Field(description="When it happened.")

    @classmethod
    def from_domain(cls, entry: PresetHistoryEntry) -> PresetHistoryEntryResponse:
        """Build from a recorded entry."""
        return cls(
            id=entry.id,
            action=entry.action,
            actor_id=entry.actor_id,
            via_token=entry.via_token,
            cause=entry.cause,
            changes=entry.changes,
            created_at=entry.at,
            undoes=entry.undoes,
        )


class PresetUndoRequest(RequestModel):
    """Which of an entry's changes to put back."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"fields": ["label"]}]})

    fields: list[str] | None = Field(
        default=None,
        max_length=200,
        description="Only these changed fields (as the entry names them); every "
        + "change that still stands when omitted.",
    )


class PresetUndoSkipped(BaseModel):
    """A change left alone, and why."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"field": "label", "reason": "changed_since"}]}
    )

    field: str = Field(description="The changed field, as the entry names it.")
    reason: SkipReason = Field(
        description="`changed_since`: it has changed again. `not_undoable`: it "
        + "cannot be set back. `not_allowed`: putting it back was refused."
    )


class PresetUndoResponse(BaseModel):
    """What an undo put back and what it left alone."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "entry_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e31",
                    "preset_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e30",
                    "restored": ["definition"],
                    "skipped": [{"field": "label", "reason": "changed_since"}],
                }
            ]
        }
    )

    entry_id: uuid.UUID = Field(description="The entry that was undone.")
    preset_id: uuid.UUID = Field(description="The saved field it changed.")
    restored: list[str] = Field(description="The fields put back.")
    skipped: list[PresetUndoSkipped] = Field(description="The fields left alone.")

    @classmethod
    def from_domain(cls, outcome: PresetUndoOutcome) -> PresetUndoResponse:
        """Build from the outcome of an undo."""
        return cls(
            entry_id=outcome.entry_id,
            preset_id=outcome.preset_id,
            restored=list(outcome.restored),
            skipped=[
                PresetUndoSkipped(field=s.field, reason=s.reason)
                for s in outcome.skipped
            ],
        )
