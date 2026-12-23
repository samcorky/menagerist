"""Put back what an earlier change to a saved field, group or list changed."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from app.modules.presets.application.permissions import PresetPermission
from app.modules.presets.application.update_preset import (
    UpdatePreset,
    UpdatePresetCommand,
)
from app.modules.presets.domain.errors import (
    HistoryEntryNotFoundError,
    NotUndoableError,
    PresetNotFoundError,
)
from app.modules.presets.domain.preset_history import (
    PresetAction,
    PresetCause,
    preset_values,
)
from app.modules.presets.ports.unit_of_work import PresetUnitOfWork
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import CommandHandler
from app.shared_kernel.errors import DomainError
from app.shared_kernel.undo import REMOVE, Skipped, SkipReason, plan_undo

if TYPE_CHECKING:
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

# What can be set again. The kind never changes, and the version follows the contents.
_SETTABLE = frozenset({"label", "description", "definition"})
_FOLLOWS = frozenset({"kind", "version"})


@dataclass(kw_only=True)
class UndoPresetChangeCommand:
    """Request to put back an entry about a preset, all of it or the named fields."""

    preset_id: uuid.UUID
    entry_id: uuid.UUID
    fields: tuple[str, ...] | None = None


@dataclass(frozen=True, kw_only=True)
class PresetUndoOutcome:
    """What an undo put back and what it left alone."""

    entry_id: uuid.UUID
    preset_id: uuid.UUID
    restored: tuple[str, ...]
    skipped: tuple[Skipped, ...]


class UndoPresetChange(
    CommandHandler[PresetUnitOfWork, UndoPresetChangeCommand, PresetUndoOutcome]
):
    """Undo a change to a preset as a new change that names it.

    A field is put back only while the preset still holds what that entry made it.
    Only a change to its label, description or contents can be put back; putting the
    contents back is a new version.
    """

    access: ClassVar[Access] = Content(PresetPermission.PRESET_WRITE)

    def __init__(
        self, uow: PresetUnitOfWork, guard: AccessGuard, update: UpdatePreset
    ) -> None:
        super().__init__(uow, guard)
        self._update = update

    async def _handle(
        self, command: UndoPresetChangeCommand, actor: Actor
    ) -> PresetUndoOutcome:
        """Plan against what the preset holds now, then apply and record."""
        scope = self.scope(actor)
        async with self._uow as repos:
            preset = await repos.presets.get(command.preset_id, scope=scope)
            if preset is None:
                raise PresetNotFoundError(f"Preset {command.preset_id} not found")
            entry = (
                None
                if repos.history is None
                else await repos.history.get(
                    command.preset_id, command.entry_id, scope=scope
                )
            )
            if entry is None:
                raise HistoryEntryNotFoundError("History entry not found")
            held = preset_values(preset)
        if entry.action is not PresetAction.UPDATED:
            raise NotUndoableError("Only a change to a saved field can be undone")
        changes = {k: v for k, v in entry.changes.items() if k not in _FOLLOWS}
        plan = plan_undo(changes, held, command.fields, settable=_SETTABLE.__contains__)
        if plan.restore:
            try:
                await self._update.handle(
                    _update_command(command, entry.id, plan.restore), actor
                )
            except DomainError:
                return _outcome(
                    entry.id,
                    command,
                    (),
                    (
                        *plan.skipped,
                        *(
                            Skipped(field=f, reason=SkipReason.NOT_ALLOWED)
                            for f in plan.restore
                        ),
                    ),
                )
        return _outcome(entry.id, command, tuple(plan.restore), plan.skipped)


def _outcome(
    entry_id: uuid.UUID,
    command: UndoPresetChangeCommand,
    restored: tuple[str, ...],
    skipped: tuple[Skipped, ...],
) -> PresetUndoOutcome:
    return PresetUndoOutcome(
        entry_id=entry_id,
        preset_id=command.preset_id,
        restored=restored,
        skipped=skipped,
    )


def _or(value: Any, empty: Any) -> Any:  # noqa: ANN401 - whatever the field held
    return empty if value is REMOVE or value is None else value


def _update_command(
    command: UndoPresetChangeCommand, entry_id: uuid.UUID, restore: dict[str, Any]
) -> UpdatePresetCommand:
    out = UpdatePresetCommand(
        preset_id=command.preset_id, cause=PresetCause.UNDO, undoes=entry_id
    )
    if "label" in restore:
        out.label = restore["label"]
    if "description" in restore:
        out.description = _or(restore["description"], "")
    if "definition" in restore:
        out.definition = restore["definition"]
    return out
