"""What a change to settings says, for the history of the instance or of a person.

Each entry names the settings it changed, with what each was and became. Secrets are
never tunable settings, so no value kept here is one.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from app.modules.settings.domain.setting import SettingScope
from app.shared_kernel.changes import Changes


class SettingsAction(StrEnum):
    """What happened to some settings."""

    UPDATED = "updated"
    RESET = "reset"


class SettingsCause(StrEnum):
    """Why: a person's edit, or the system saving values itself."""

    EDIT = "edit"
    SYSTEM = "system"


@dataclass(frozen=True, kw_only=True)
class SettingsChange:
    """One save or reset of settings; `owner_id` is none for the instance."""

    action: SettingsAction
    scope: SettingScope
    owner_id: uuid.UUID | None
    changes: Changes
    at: datetime
    cause: SettingsCause = SettingsCause.EDIT


@dataclass(frozen=True, kw_only=True)
class SettingsHistoryEntry:
    """One recorded change, as a History card reads it."""

    id: uuid.UUID
    action: SettingsAction
    actor_id: uuid.UUID
    via_token: bool
    cause: SettingsCause
    changes: Changes = field(default_factory=dict)
    at: datetime
