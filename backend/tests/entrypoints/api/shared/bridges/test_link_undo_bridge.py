"""The graph's port for undoing a change to a match, over the enrichment use case."""

import uuid
from datetime import UTC, datetime

import pytest

from app.entrypoints.api.shared.bridges.link_undo import EnrichmentLinkUndo
from app.modules.enrichment.application.undo_link_change import (
    Left,
    UndoLinkChangeCommand,
    UndoLinkOutcome,
)
from app.modules.enrichment.domain.link_history import LinkAction
from app.modules.graph.domain.history import HistoryEntry, HistoryKind
from app.modules.graph.domain.undo import SkipReason
from app.shared_kernel.actor import SYSTEM_ACTOR


class _Recording:
    def __init__(self, outcome: UndoLinkOutcome) -> None:
        self.outcome = outcome
        self.commands: list[UndoLinkChangeCommand] = []

    async def handle(
        self, command: UndoLinkChangeCommand, actor: object
    ) -> UndoLinkOutcome:
        self.commands.append(command)
        return self.outcome


@pytest.mark.parametrize(
    ("kind", "action"),
    [
        (HistoryKind.LINK_ADDED, LinkAction.ADDED),
        (HistoryKind.LINK_UPDATED, LinkAction.UPDATED),
        (HistoryKind.LINK_REMOVED, LinkAction.REMOVED),
    ],
)
async def test_an_entry_goes_to_the_enrichment_use_case(
    kind: HistoryKind, action: LinkAction
) -> None:
    """The outcome comes back in the graph's own terms."""
    item, link, run = uuid.uuid7(), uuid.uuid7(), uuid.uuid7()
    entry = HistoryEntry.for_link(
        link,
        None,
        item,
        kind,
        SYSTEM_ACTOR,
        {"kind": {"new": "movie"}},
        datetime.now(UTC),
    )
    enrichment = _Recording(
        UndoLinkOutcome(
            restored=("kind",), skipped=(("fields.year", Left.CHANGED_SINCE),)
        )
    )

    done = await EnrichmentLinkUndo(enrichment).undo(entry, SYSTEM_ACTOR, run)  # type: ignore[arg-type]

    (command,) = enrichment.commands
    assert (command.action, command.link_id, command.item_id, command.run_id) == (
        action,
        link,
        item,
        run,
    )
    assert command.entry_id == entry.id
    assert done.restored == ("kind",)
    assert [(s.field, s.reason) for s in done.skipped] == [
        ("fields.year", SkipReason.CHANGED_SINCE)
    ]
