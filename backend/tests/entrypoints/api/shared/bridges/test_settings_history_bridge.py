"""Settings changes, kept in the shared history the graph owns."""

import uuid
from datetime import UTC, datetime

from app.entrypoints.api.shared.bridges.settings_history import (
    INSTANCE_SUBJECT_ID,
    GraphSettingsHistory,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.domain.history import HistoryKind, SubjectKind
from app.modules.settings.domain.setting import SettingScope
from app.modules.settings.domain.settings_history import (
    SettingsAction,
    SettingsCause,
    SettingsChange,
)
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest

ADMIN = Actor(id=uuid.UUID(int=1), roles=frozenset({"admin"}))
ALICE = uuid.UUID(int=2)


def _change(scope: SettingScope, owner: uuid.UUID | None) -> SettingsChange:
    return SettingsChange(
        action=SettingsAction.UPDATED,
        scope=scope,
        owner_id=owner,
        changes={"backup.keep_last": {"old": 3, "new": 5}},
        at=datetime.now(UTC),
    )


async def test_an_instance_change_has_no_owner_and_one_shared_subject() -> None:
    """Only an unrestricted reader finds it."""
    repos = build_in_memory_graph_repos()
    history = GraphSettingsHistory(repos)

    await history.record(_change(SettingScope.INSTANCE, None), ADMIN)

    assert repos.history is not None
    found = await repos.history.page_for_subject(
        SubjectKind.INSTANCE_SETTINGS,
        INSTANCE_SUBJECT_ID,
        scope=ContentFilter.everyone(),
        page=PageRequest(),
    )
    (entry,) = found.items
    assert (entry.kind, entry.owner_id) == (HistoryKind.SETTINGS_UPDATED, None)
    mine = await history.page(
        SettingScope.INSTANCE,
        None,
        content=ContentFilter.everyone(),
        page=PageRequest(),
    )
    assert [e.cause for e in mine.items] == [SettingsCause.EDIT]
    assert mine.items[0].changes == {"backup.keep_last": {"old": 3, "new": 5}}


async def test_a_persons_changes_are_theirs_alone() -> None:
    """Their own scope reads them; another person's does not."""
    history = GraphSettingsHistory(build_in_memory_graph_repos())
    await history.record(_change(SettingScope.USER, ALICE), ADMIN)

    own = await history.page(
        SettingScope.USER, ALICE, content=ContentFilter.of(ALICE), page=PageRequest()
    )
    other = await history.page(
        SettingScope.USER,
        ALICE,
        content=ContentFilter.of(uuid.UUID(int=3)),
        page=PageRequest(),
    )

    assert len(own.items) == 1
    assert other.items == []


async def test_without_a_history_nothing_is_kept_or_read() -> None:
    """A graph with no history makes these no-ops."""
    repos = build_in_memory_graph_repos()
    repos.history = None
    history = GraphSettingsHistory(repos)

    await history.record(_change(SettingScope.INSTANCE, None), ADMIN)

    page = await history.page(
        SettingScope.INSTANCE,
        None,
        content=ContentFilter.everyone(),
        page=PageRequest(),
    )
    assert page.items == []
