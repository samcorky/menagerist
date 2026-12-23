"""Writing a change to settings into the history, with the change."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.modules.settings.domain.settings_history import (
    SettingsAction,
    SettingsCause,
    SettingsChange,
)
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    import uuid

    from app.modules.settings.domain.setting import SettingScope
    from app.modules.settings.ports.unit_of_work import SettingsRepos
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.changes import Changes


async def record_settings(
    repos: SettingsRepos,
    actor: Actor,
    scope: SettingScope,
    owner_id: uuid.UUID | None,
    action: SettingsAction,
    changes: Changes,
) -> None:
    """Add the entry in the same unit of work, when something changed."""
    if repos.history is None or not changes:
        return
    await repos.history.record(
        SettingsChange(
            action=action,
            scope=scope,
            owner_id=owner_id,
            changes=changes,
            at=datetime.now(UTC),
            cause=(
                SettingsCause.SYSTEM
                if actor.id == SYSTEM_ACTOR.id
                else SettingsCause.EDIT
            ),
        ),
        actor,
    )
