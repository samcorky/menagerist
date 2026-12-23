"""What a change to a saved field, field group or saved list says, for its history."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from app.shared_kernel.changes import Changes

if TYPE_CHECKING:
    from app.modules.presets.domain.preset import Preset


class PresetAction(StrEnum):
    """What happened to a preset."""

    CREATED = "created"
    UPDATED = "updated"
    DELETED = "deleted"


class PresetCause(StrEnum):
    """Why: a person's edit, an import of presets, or putting a change back."""

    EDIT = "edit"
    IMPORT = "import"
    UNDO = "undo"


@dataclass(frozen=True, kw_only=True)
class PresetChange:
    """One change to a preset, owned by the preset's owner."""

    action: PresetAction
    preset_id: uuid.UUID
    owner_id: uuid.UUID | None
    changes: Changes
    at: datetime
    cause: PresetCause = PresetCause.EDIT
    undoes: uuid.UUID | None = None


@dataclass(frozen=True, kw_only=True)
class PresetHistoryEntry:
    """One recorded change, as the preset's History card reads it."""

    id: uuid.UUID
    preset_id: uuid.UUID
    action: PresetAction
    actor_id: uuid.UUID
    via_token: bool
    cause: PresetCause
    changes: Changes = field(default_factory=dict)
    at: datetime
    undoes: uuid.UUID | None = None


def preset_values(preset: Preset) -> dict[str, Any]:
    """A flat copy of what a history entry keeps of a preset."""
    return {
        "kind": preset.kind,
        "label": preset.label,
        "description": preset.description,
        "definition": preset.definition,
        "version": preset.version,
    }
