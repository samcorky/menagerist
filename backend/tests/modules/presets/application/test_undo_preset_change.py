"""Putting back what an entry of a preset's history changed."""

import uuid
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.presets.adapters.persistence.in_memory_preset_history import (
    InMemoryPresetHistory,
)
from app.modules.presets.adapters.persistence.in_memory_preset_repository import (
    InMemoryPresetRepository,
)
from app.modules.presets.application.create_preset import (
    CreatePreset,
    CreatePresetCommand,
)
from app.modules.presets.application.undo_preset_change import (
    UndoPresetChange,
    UndoPresetChangeCommand,
)
from app.modules.presets.application.update_preset import (
    UpdatePreset,
    UpdatePresetCommand,
)
from app.modules.presets.domain.errors import (
    HistoryEntryNotFoundError,
    InvalidPresetDefinitionError,
    NotUndoableError,
    PresetNotFoundError,
)
from app.modules.presets.domain.preset_history import PresetCause
from app.modules.presets.ports.unit_of_work import PresetRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.undo import SkipReason
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork

if TYPE_CHECKING:
    from app.modules.presets.domain.preset import Preset

ME = Actor(id=uuid.UUID(int=1), roles=frozenset({"member"}))
GUARD = InMemoryAccessGuard()
OPTIONS = {"options": ["Mint"]}


class _World:
    def __init__(self) -> None:
        self.history = InMemoryPresetHistory()
        self.repos = PresetRepos(
            presets=InMemoryPresetRepository(), history=self.history
        )
        self.uow = InMemoryUnitOfWork(self.repos)

    def undo(self, update: UpdatePreset | None = None) -> UndoPresetChange:
        return UndoPresetChange(
            self.uow, GUARD, update or UpdatePreset(self.uow, GUARD)
        )

    async def create(self) -> uuid.UUID:
        made = await CreatePreset(self.uow, GUARD).handle(
            CreatePresetCommand(kind="choice_list", label="Grades", definition=OPTIONS),
            ME,
        )
        return made.id

    async def update(
        self,
        preset_id: uuid.UUID,
        *,
        label: str | None = None,
        description: str | None = None,
        definition: dict[str, Any] | None = None,
    ) -> None:
        await UpdatePreset(self.uow, GUARD).handle(
            UpdatePresetCommand(
                preset_id=preset_id,
                label=label,
                description=description,
                definition=definition,
            ),
            ME,
        )

    def command(
        self, preset_id: uuid.UUID, index: int, fields: tuple[str, ...] | None = None
    ) -> UndoPresetChangeCommand:
        change, _ = self.history.recorded[index]
        return UndoPresetChangeCommand(
            preset_id=preset_id, entry_id=self.history._ids[id(change)], fields=fields
        )

    async def held(self, preset_id: uuid.UUID) -> Preset:
        found = await self.repos.presets.get(preset_id, scope=ContentFilter.of(ME.id))
        assert found is not None
        return found


async def test_a_new_definition_is_put_back_as_a_further_version() -> None:
    """The contents return, the version moves on, and the undo names its entry."""
    world = _World()
    preset_id = await world.create()
    await world.update(preset_id, definition={"options": ["Mint", "Good"]})

    outcome = await world.undo().handle(world.command(preset_id, 1), ME)

    assert outcome.restored == ("definition",)
    held = await world.held(preset_id)
    assert (held.definition, held.version) == (OPTIONS, 3)
    last, _ = world.history.recorded[-1]
    assert (last.cause, last.undoes) == (
        PresetCause.UNDO,
        world.command(preset_id, 1).entry_id,
    )


async def test_a_field_changed_again_since_is_left_alone() -> None:
    """Only what still stands is put back; the rest is reported."""
    world = _World()
    preset_id = await world.create()
    await world.update(preset_id, label="Condition", description="Of a disc")
    await world.update(preset_id, label="Again")

    outcome = await world.undo().handle(world.command(preset_id, 1), ME)

    assert outcome.restored == ("description",)
    assert [(s.field, s.reason) for s in outcome.skipped] == [
        ("label", SkipReason.CHANGED_SINCE)
    ]


async def test_an_empty_old_description_clears_it() -> None:
    """Putting back nothing leaves the description empty."""
    world = _World()
    preset_id = await world.create()
    await world.update(preset_id, description="Of a disc")

    outcome = await world.undo().handle(world.command(preset_id, 1), ME)

    assert outcome.restored == ("description",)
    assert not (await world.held(preset_id)).description


async def test_a_refused_restore_is_reported_not_raised() -> None:
    """If putting a field back breaks a rule, it is listed as not allowed."""
    world = _World()
    preset_id = await world.create()
    await world.update(preset_id, label="Condition")

    class _Refuses(UpdatePreset):
        async def _handle(self, command: UpdatePresetCommand, actor: Actor) -> Preset:
            raise InvalidPresetDefinitionError("no")

    outcome = await world.undo(_Refuses(world.uow, GUARD)).handle(
        world.command(preset_id, 1), ME
    )

    assert outcome.restored == ()
    assert [(s.field, s.reason) for s in outcome.skipped] == [
        ("label", SkipReason.NOT_ALLOWED)
    ]


async def test_a_creation_cannot_be_undone() -> None:
    """Only an update has an old value to put back."""
    world = _World()
    preset_id = await world.create()

    with pytest.raises(NotUndoableError):
        await world.undo().handle(world.command(preset_id, 0), ME)


async def test_unknown_entries_and_presets_are_not_found() -> None:
    """Both are refused, and so is a preset kept without a recorder."""
    world = _World()
    preset_id = await world.create()

    with pytest.raises(HistoryEntryNotFoundError):
        await world.undo().handle(
            UndoPresetChangeCommand(preset_id=preset_id, entry_id=uuid.uuid7()), ME
        )
    with pytest.raises(PresetNotFoundError):
        await world.undo().handle(
            UndoPresetChangeCommand(preset_id=uuid.uuid7(), entry_id=uuid.uuid7()), ME
        )
    bare = InMemoryUnitOfWork(PresetRepos(presets=world.repos.presets))
    with pytest.raises(HistoryEntryNotFoundError):
        await UndoPresetChange(bare, GUARD, UpdatePreset(bare, GUARD)).handle(
            UndoPresetChangeCommand(preset_id=preset_id, entry_id=uuid.uuid7()), ME
        )


async def test_nothing_still_standing_puts_nothing_back() -> None:
    """When every field changed again, there is nothing to apply."""
    world = _World()
    preset_id = await world.create()
    await world.update(preset_id, label="Condition")
    await world.update(preset_id, label="Again")

    outcome = await world.undo().handle(world.command(preset_id, 1), ME)

    assert outcome.restored == ()
    assert [s.reason for s in outcome.skipped] == [SkipReason.CHANGED_SINCE]
