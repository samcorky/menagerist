"""A preset's changes, kept in the shared history the graph owns."""

import uuid
from datetime import UTC, datetime

from app.entrypoints.api.shared.bridges.preset_history import GraphPresetHistory
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.domain.history import HistoryKind, SubjectKind
from app.modules.presets.domain.preset_history import (
    PresetAction,
    PresetCause,
    PresetChange,
)
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest

OWNER = uuid.UUID(int=1)
ACTOR = Actor(id=OWNER, roles=frozenset({"member"}))


def _change(
    preset_id: uuid.UUID, action: PresetAction, owner: uuid.UUID | None = OWNER
) -> PresetChange:
    return PresetChange(
        action=action,
        preset_id=preset_id,
        owner_id=owner,
        changes={"label": {"new": "Condition"}},
        at=datetime.now(UTC),
    )


async def test_a_change_is_kept_as_an_entry_about_the_preset() -> None:
    """The entry is owned by the preset's owner and concerns no item."""
    repos = build_in_memory_graph_repos()
    history = GraphPresetHistory(repos)
    preset_id = uuid.uuid7()

    await history.record(_change(preset_id, PresetAction.CREATED), ACTOR)

    assert repos.history is not None
    page = await repos.history.page_for_subject(
        SubjectKind.PRESET,
        preset_id,
        scope=ContentFilter.of(OWNER),
        page=PageRequest(),
    )
    (entry,) = page.items
    assert (entry.kind, entry.owner_id, entry.item_ids) == (
        HistoryKind.PRESET_CREATED,
        OWNER,
        (),
    )


async def test_entries_are_read_back_as_the_presets_own() -> None:
    """In the owner's scope only."""
    history = GraphPresetHistory(build_in_memory_graph_repos())
    preset_id = uuid.uuid7()
    await history.record(_change(preset_id, PresetAction.UPDATED), ACTOR)

    mine = await history.page(
        preset_id, scope=ContentFilter.of(OWNER), page=PageRequest()
    )
    theirs = await history.page(
        preset_id, scope=ContentFilter.of(uuid.UUID(int=2)), page=PageRequest()
    )

    (entry,) = mine.items
    assert (entry.action, entry.cause) == (PresetAction.UPDATED, PresetCause.EDIT)
    assert theirs.items == []


async def test_purging_forgets_the_presets_entries() -> None:
    """Only that preset's."""
    history = GraphPresetHistory(build_in_memory_graph_repos())
    gone, kept = uuid.uuid7(), uuid.uuid7()
    for preset_id in (gone, kept):
        await history.record(_change(preset_id, PresetAction.CREATED), ACTOR)

    await history.purge(gone)

    scope = ContentFilter.of(OWNER)
    assert (await history.page(gone, scope=scope, page=PageRequest())).items == []
    assert len((await history.page(kept, scope=scope, page=PageRequest())).items) == 1


async def test_without_a_history_nothing_is_kept_or_read() -> None:
    """A graph with no history makes these no-ops."""
    repos = build_in_memory_graph_repos()
    repos.history = None
    history = GraphPresetHistory(repos)
    preset_id = uuid.uuid7()

    await history.record(_change(preset_id, PresetAction.CREATED), ACTOR)
    await history.purge(preset_id)

    page = await history.page(
        preset_id, scope=ContentFilter.of(OWNER), page=PageRequest()
    )
    assert page.items == []
