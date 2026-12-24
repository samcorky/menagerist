"""The enrichment-to-graph bridge for history: links show in the item's history."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from app.entrypoints.api.shared.bridges.link_history import GraphLinkHistory
from app.modules.enrichment.domain.link_history import LinkAction, LinkChange, Origin
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.domain.history import ChangeCause, HistoryKind, SubjectKind
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.content_filter import ContentFilter

ALICE = uuid.UUID(int=101)
ITEM = uuid.UUID(int=7)
AT = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)


def _change(action: LinkAction, origin: Origin = Origin()) -> LinkChange:
    return LinkChange(
        action=action,
        link_id=uuid.uuid7(),
        item_id=ITEM,
        owner_id=ALICE,
        provider="films",
        changes={"external_id": {"new": "m1"}},
        at=AT,
        origin=origin,
    )


@pytest.mark.parametrize(
    ("action", "kind"),
    [
        (LinkAction.ADDED, HistoryKind.LINK_ADDED),
        (LinkAction.UPDATED, HistoryKind.LINK_UPDATED),
        (LinkAction.REMOVED, HistoryKind.LINK_REMOVED),
    ],
)
async def test_a_link_change_is_in_the_items_history(
    action: LinkAction, kind: HistoryKind
) -> None:
    """The entry is about the link, belongs to its owner and names the item."""
    repos = build_in_memory_graph_repos()
    assert repos.history is not None
    change = _change(action)

    await GraphLinkHistory(repos).record(change, SYSTEM_ACTOR)

    (entry,) = await repos.history.list_for_item(ITEM, scope=ContentFilter.of(ALICE))
    assert entry.subject_kind is SubjectKind.ENRICHMENT_LINK
    assert entry.subject_id == change.link_id
    assert entry.kind is kind
    assert (entry.owner_id, entry.item_ids, entry.at) == (ALICE, (ITEM,), AT)
    assert entry.changes == change.changes
    assert entry.cause is ChangeCause.ENRICHMENT


async def test_the_run_and_the_entry_an_undo_puts_back_are_kept() -> None:
    """A run groups its entries, and an undo says which entry it reverses."""
    repos = build_in_memory_graph_repos()
    assert repos.history is not None
    run_id, undone, group = uuid.uuid7(), uuid.uuid7(), uuid.uuid7()

    await GraphLinkHistory(repos).record(
        _change(
            LinkAction.REMOVED,
            Origin(cause="undo", run_id=run_id, undoes=undone, group_id=group),
        ),
        SYSTEM_ACTOR,
    )

    (entry,) = await repos.history.list_for_item(ITEM, scope=ContentFilter.of(ALICE))
    assert (entry.cause, entry.run_id, entry.undoes, entry.group_id) == (
        ChangeCause.UNDO,
        run_id,
        undone,
        group,
    )


async def test_nothing_is_kept_where_there_is_no_history() -> None:
    """A graph without history takes the change quietly."""
    repos = replace(build_in_memory_graph_repos(), history=None)

    await GraphLinkHistory(repos).record(_change(LinkAction.ADDED), SYSTEM_ACTOR)
