"""The Status page's line for the enrichment queue."""

from typing import NoReturn
from unittest.mock import AsyncMock

import pytest

from app.entrypoints.api.shared.bridges.enrichment_queue_check import (
    QUEUE_KEY,
    EnrichmentQueueCheck,
)
from app.modules.enrichment.application.assess_enrichment_queue import QueueHealth
from app.modules.system.domain.readiness import CheckStatus


def check(health: QueueHealth, *, sources_on: bool = True) -> EnrichmentQueueCheck:
    """A check over a queue in the given state."""
    return EnrichmentQueueCheck(
        AsyncMock(return_value=health), AsyncMock(return_value=sources_on)
    )


async def test_a_quiet_queue_passes() -> None:
    """Nothing waiting is the usual state."""
    [(key, row)] = (await check(QueueHealth()).run()).items()

    assert (key, row.observed_value, row.observed_unit) == (QUEUE_KEY, 0, "runs")
    assert (row.status, row.output) == (CheckStatus.PASS, None)


async def test_runs_waiting_their_turn_are_fine() -> None:
    """Only a run left too long is trouble."""
    row = (await check(QueueHealth(waiting=3)).run())[QUEUE_KEY]

    assert (row.observed_value, row.status) == (3, CheckStatus.PASS)


@pytest.mark.parametrize(
    ("health", "words"),
    [
        (
            QueueHealth(waiting=1, stalled=1),
            "1 run has not moved for over an hour. Check that the worker is running.",
        ),
        (
            QueueHealth(waiting=3, stalled=2, failed_recently=1),
            (
                "2 runs have not moved for over an hour. Check that the worker is "
                + "running. 1 run could not finish in the last day."
            ),
        ),
        (QueueHealth(failed_recently=2), "2 runs could not finish in the last day."),
    ],
)
async def test_stalled_or_failed_runs_warn(health: QueueHealth, words: str) -> None:
    """With what to do, and no one's items or names."""
    row = (await check(health).run())[QUEUE_KEY]

    assert (row.status, row.output) == (CheckStatus.WARN, words)


async def test_with_no_source_on_and_no_runs_there_is_no_line() -> None:
    """A server that does not enrich has nothing to show."""
    assert await check(QueueHealth(), sources_on=False).run() == {}
    assert await check(QueueHealth(waiting=1), sources_on=False).run() != {}


async def test_a_check_that_cannot_run_only_warns() -> None:
    """It never fails readiness."""

    async def broken() -> NoReturn:
        raise RuntimeError("secret")

    row = (await EnrichmentQueueCheck(broken, AsyncMock(return_value=True)).run())[
        QUEUE_KEY
    ]

    assert (row.observed_value, row.status) == ("unknown", CheckStatus.WARN)
    assert "secret" not in str(row.output)
