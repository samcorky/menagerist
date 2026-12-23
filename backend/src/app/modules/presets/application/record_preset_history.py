"""Writing a change to a preset into its history, with the change."""

from typing import TYPE_CHECKING

from app.modules.presets.domain.preset_history import (
    PresetAction,
    PresetCause,
    PresetChange,
    preset_values,
)
from app.shared_kernel.changes import changes_between

if TYPE_CHECKING:
    import uuid

    from app.modules.presets.domain.preset import Preset
    from app.modules.presets.ports.unit_of_work import PresetRepos
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.changes import Changes


async def record_preset(
    repos: PresetRepos,
    actor: Actor,
    preset: Preset,
    action: PresetAction,
    changes: Changes,
    *,
    cause: PresetCause = PresetCause.EDIT,
    undoes: uuid.UUID | None = None,
) -> None:
    """Add the entry in the same unit of work, where history is kept at all."""
    if repos.history is None:
        return
    await repos.history.record(
        PresetChange(
            action=action,
            preset_id=preset.id,
            owner_id=preset.owner_id,
            changes=changes,
            at=preset.updated_at,
            cause=cause,
            undoes=undoes,
        ),
        actor,
    )


async def record_created(
    repos: PresetRepos,
    actor: Actor,
    preset: Preset,
    *,
    cause: PresetCause = PresetCause.EDIT,
) -> None:
    """Record a new preset with everything kept about it as new."""
    await record_preset(
        repos,
        actor,
        preset,
        PresetAction.CREATED,
        changes_between({}, preset_values(preset)),
        cause=cause,
    )


async def purge_history(repos: PresetRepos, preset_id: uuid.UUID) -> None:
    """Forget a preset's entries along with the preset."""
    if repos.history is not None:
        await repos.history.purge(preset_id)
