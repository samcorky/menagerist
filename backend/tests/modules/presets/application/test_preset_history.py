"""What is recorded when a preset is created, changed, deleted or imported."""

import uuid
from datetime import UTC, datetime, timedelta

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
from app.modules.presets.application.delete_preset import (
    DeletePreset,
    DeletePresetCommand,
)
from app.modules.presets.application.import_presets import (
    ImportPresets,
    ImportPresetsCommand,
)
from app.modules.presets.application.list_preset_history import (
    ListPresetHistory,
    ListPresetHistoryQuery,
)
from app.modules.presets.application.purge_expired_presets import (
    PurgeExpiredPresets,
    PurgeExpiredPresetsCommand,
)
from app.modules.presets.application.update_preset import (
    UpdatePreset,
    UpdatePresetCommand,
)
from app.modules.presets.domain.errors import PresetNotFoundError
from app.modules.presets.domain.preset_history import PresetAction, PresetCause
from app.modules.presets.ports.unit_of_work import PresetRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork

GUARD = InMemoryAccessGuard()
DEFINITION = {"property": {"type": "string"}}


class _Unused:
    async def types_using(self, preset_id: uuid.UUID) -> list[str]:
        return []


def _world() -> tuple[
    PresetRepos, InMemoryUnitOfWork[PresetRepos], InMemoryPresetHistory
]:
    history = InMemoryPresetHistory()
    repos = PresetRepos(presets=InMemoryPresetRepository(), history=history)
    return repos, InMemoryUnitOfWork(repos), history


async def _create(uow: InMemoryUnitOfWork[PresetRepos]) -> uuid.UUID:
    preset = await CreatePreset(uow, GUARD).handle(
        CreatePresetCommand(kind="field", label="Condition", definition=DEFINITION),
        SYSTEM_ACTOR,
    )
    return preset.id


async def test_creating_records_everything_as_new() -> None:
    """Creating a preset records all it holds as new."""
    _, uow, history = _world()

    await _create(uow)

    change, _ = history.recorded[0]
    assert change.action is PresetAction.CREATED
    assert change.changes["label"] == {"new": "Condition"}
    assert change.changes["version"] == {"new": 1}


async def test_changing_the_definition_records_the_new_version() -> None:
    """A new definition records the version bump and nothing else."""
    _, uow, history = _world()
    preset_id = await _create(uow)

    await UpdatePreset(uow, GUARD).handle(
        UpdatePresetCommand(
            preset_id=preset_id, definition={"property": {"type": "number"}}
        ),
        SYSTEM_ACTOR,
    )

    change, _ = history.recorded[-1]
    assert change.action is PresetAction.UPDATED
    assert change.changes["version"] == {"old": 1, "new": 2}
    assert "label" not in change.changes


async def test_an_update_that_changes_nothing_records_nothing() -> None:
    """Saving what is already there adds no entry."""
    _, uow, history = _world()
    preset_id = await _create(uow)

    await UpdatePreset(uow, GUARD).handle(
        UpdatePresetCommand(preset_id=preset_id, label="Condition"), SYSTEM_ACTOR
    )

    assert len(history.recorded) == 1


async def test_deleting_records_a_deleted_entry() -> None:
    """Deleting a preset records it."""
    _, uow, history = _world()
    preset_id = await _create(uow)

    await DeletePreset(uow, GUARD, _Unused()).handle(
        DeletePresetCommand(preset_id=preset_id), SYSTEM_ACTOR
    )

    assert history.recorded[-1][0].action is PresetAction.DELETED


async def test_importing_records_each_new_preset_as_an_import() -> None:
    """An imported preset is recorded with the import cause."""
    _, uow, history = _world()

    await ImportPresets(uow, GUARD).handle(
        ImportPresetsCommand(
            items=[{"kind": "field", "label": "Grade", "definition": DEFINITION}]
        ),
        SYSTEM_ACTOR,
    )

    assert history.recorded[0][0].cause is PresetCause.IMPORT


async def test_the_history_lists_newest_first_and_hides_unknown_presets() -> None:
    """The list is newest first and refuses a preset that is not visible."""
    repos, uow, _history = _world()
    preset_id = await _create(uow)
    await UpdatePreset(uow, GUARD).handle(
        UpdatePresetCommand(preset_id=preset_id, label="Grade"), SYSTEM_ACTOR
    )
    lister = ListPresetHistory(repos, GUARD)

    page = await lister.handle(
        ListPresetHistoryQuery(preset_id=preset_id), SYSTEM_ACTOR
    )

    assert [e.action for e in page.items] == [
        PresetAction.UPDATED,
        PresetAction.CREATED,
    ]
    with pytest.raises(PresetNotFoundError):
        await lister.handle(
            ListPresetHistoryQuery(preset_id=uuid.uuid7()), SYSTEM_ACTOR
        )


async def test_without_a_recorder_nothing_is_kept_and_the_list_is_empty() -> None:
    """Where no history is kept, nothing is recorded and the list is empty."""
    repos = PresetRepos(presets=InMemoryPresetRepository())
    uow = InMemoryUnitOfWork(repos)
    preset_id = await _create(uow)

    page = await ListPresetHistory(repos, GUARD).handle(
        ListPresetHistoryQuery(preset_id=preset_id), SYSTEM_ACTOR
    )

    assert page.items == []


async def test_purging_a_preset_forgets_its_history() -> None:
    """Purging a preset for good removes its entries."""
    repos, uow, history = _world()
    preset_id = await _create(uow)
    preset = await repos.presets.get(preset_id, scope=ContentFilter.everyone())
    assert preset is not None
    preset.deleted_at = datetime.now(UTC) - timedelta(days=40)
    await repos.presets.save(preset)

    await PurgeExpiredPresets(uow, GUARD, _Unused()).handle(
        PurgeExpiredPresetsCommand(older_than=datetime.now(UTC) - timedelta(days=30)),
        SYSTEM_ACTOR,
    )

    assert history.recorded == []
