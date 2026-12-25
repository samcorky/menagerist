"""Job-health diagnostics warn with one row per condition and never fail readiness."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import get_args
from unittest.mock import AsyncMock, MagicMock

import pytest
import time_machine
from structlog.testing import capture_logs

from app.entrypoints.api.shared.bridges import scheduler_jobs_check
from app.entrypoints.api.shared.bridges.scheduler_jobs_check import (
    ALL_KEYS,
    FAILING_KEY,
    OTHER_KEY,
    OVERDUE_KEY,
    QUEUE_KEYS,
    STALE_KEY,
    STUCK_KEY,
    SchedulerJobsCheck,
)
from app.modules.scheduling.application.assess_job_health import (
    AdvisedJob,
    AssessJobHealth,
    JobHealth,
    LaneBacklog,
)
from app.modules.system.adapters.platform.readiness_check_registry import (
    ReadinessCheckRegistry,
)
from app.modules.system.domain.readiness import CheckStatus
from app.platform.config.scheduler import SchedulerSettings, get_scheduler_settings
from app.shared_kernel.jobs import (
    HealthAdvice,
    HealthRule,
    JobDefinition,
    JobSituation,
    Lane,
)

NOW = datetime(2026, 11, 16, 12, tzinfo=UTC)


def _check(monkeypatch: pytest.MonkeyPatch, health: JobHealth) -> SchedulerJobsCheck:
    monkeypatch.setattr(AssessJobHealth, "handle", AsyncMock(return_value=health))
    return SchedulerJobsCheck(
        MagicMock(),
        registry=MagicMock(),
        schedules=MagicMock(),
        evaluator=MagicMock(),
    )


@time_machine.travel(NOW, tick=False)
async def test_healthy_jobs_pass_on_every_row(monkeypatch: pytest.MonkeyPatch) -> None:
    """Five compact rows, all passing, with no output."""
    rows = await _check(monkeypatch, JobHealth()).run()
    assert tuple(rows) == ALL_KEYS
    assert all(row.status is CheckStatus.PASS for row in rows.values())
    assert all(row.output is None and row.observed_value == 0 for row in rows.values())
    assert all(row.time == NOW for row in rows.values())


async def test_each_condition_warns_on_its_own_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Names are listed in one sentence per row, never as a row per job."""
    health = JobHealth(
        overdue=("Backup", "Purge"),
        stuck=("Sync",),
        failing=("A", "B", "C"),
        stale=("Backup",),
        backlogs=(
            LaneBacklog(
                lane=Lane.HEAVY,
                waiting=("Thumbnails",),
                oldest_wait=timedelta(hours=2, minutes=5),
                blocker="Backup",
            ),
        ),
    )
    rows = await _check(monkeypatch, health).run()
    assert (
        rows[OVERDUE_KEY].output
        == "Backup and Purge did not start at the scheduled time."
    )
    assert rows[STUCK_KEY].output == "Sync running for longer than expected."
    assert rows[FAILING_KEY].output == "A, B and C failed on recent runs."
    assert (
        rows[STALE_KEY].output == "Backup has not succeeded for longer than expected."
    )
    heavy = rows[QUEUE_KEYS[Lane.HEAVY]]
    assert heavy.status is CheckStatus.WARN
    assert heavy.output == "Thumbnails waiting 2 h 5 min, behind Backup."
    assert heavy.observed_value == 1
    assert rows[QUEUE_KEYS[Lane.DEFAULT]].status is CheckStatus.PASS
    assert rows[OVERDUE_KEY].observed_value == 2


async def test_a_warning_links_to_the_scheduled_tasks_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only a row with something to act on carries the link, as an absolute URI."""
    health = JobHealth(overdue=("Backup",))
    monkeypatch.setattr(AssessJobHealth, "handle", AsyncMock(return_value=health))
    check = SchedulerJobsCheck(
        MagicMock(),
        registry=MagicMock(),
        schedules=MagicMock(),
        evaluator=MagicMock(),
        public_origin="https://menagerist.example.com",
    )
    rows = await check.run()
    assert rows[OVERDUE_KEY].links == {
        "related": "https://menagerist.example.com/admin/scheduled-tasks"
    }
    assert rows[STUCK_KEY].links == {}


async def test_no_public_origin_means_no_link(monkeypatch: pytest.MonkeyPatch) -> None:
    """The draft asks for absolute URIs, so without an origin the row has none."""
    health = JobHealth(overdue=("Backup",))
    rows = await _check(monkeypatch, health).run()
    assert rows[OVERDUE_KEY].links == {}


@pytest.mark.parametrize(
    ("wait", "text"),
    [
        (timedelta(seconds=10), "1 min"),
        (timedelta(hours=3), "3 h"),
        (timedelta(minutes=42), "42 min"),
    ],
)
async def test_unattended_queue_says_nothing_is_running(
    monkeypatch: pytest.MonkeyPatch, wait: timedelta, text: str
) -> None:
    """With no blocker the lane has no consumer, which reads differently."""
    health = JobHealth(
        backlogs=(
            LaneBacklog(
                lane=Lane.DEFAULT, waiting=("X",), oldest_wait=wait, blocker=None
            ),
        )
    )
    row = (await _check(monkeypatch, health).run())[QUEUE_KEYS[Lane.DEFAULT]]
    assert row.output == f"X waiting {text}, and nothing is running in this queue."


async def test_check_failure_warns_on_every_row_without_leaking_details() -> None:
    """Diagnostics failures cannot fail readiness or disclose connection details."""
    check = SchedulerJobsCheck(
        MagicMock(side_effect=OSError("private connection details")),
        registry=MagicMock(),
        schedules=MagicMock(),
        evaluator=MagicMock(),
    )
    rows = await check.run()
    assert tuple(rows) == ALL_KEYS
    for row in rows.values():
        assert row.status is CheckStatus.WARN
        assert row.output == "Job health could not be checked."


async def test_database_outage_is_a_one_line_warning() -> None:
    """An unreachable database logs without a traceback."""
    import socket

    from structlog.testing import capture_logs

    check = SchedulerJobsCheck(
        MagicMock(side_effect=socket.gaierror(-2, "unknown host")),
        registry=MagicMock(),
        schedules=MagicMock(),
        evaluator=MagicMock(),
    )
    with capture_logs() as logs:
        await check.run()
    (entry,) = [e for e in logs if e["event"] == "job health check failed"]
    assert entry["log_level"] == "warning"
    assert "exc_info" not in entry


async def test_warnings_keep_readiness_healthy(monkeypatch: pytest.MonkeyPatch) -> None:
    """A scheduler problem warns in the report and never fails readiness."""
    health = JobHealth(failing=("A",))
    report = await ReadinessCheckRegistry([_check(monkeypatch, health)]).check()
    assert report.status is CheckStatus.WARN


async def test_several_stale_jobs_are_named_in_the_plural(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sentence agrees with the number of jobs."""
    rows = await _check(monkeypatch, JobHealth(stale=("A", "B"))).run()
    assert (
        rows[STALE_KEY].output == "A and B have not succeeded for longer than expected."
    )


async def test_switched_off_rules_reach_the_assessment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The setting's names become the rules the assessment skips."""
    monkeypatch.setenv("MENAGERIST_SCHEDULER_DISABLED_HEALTH_RULES", "stuck, stale")
    get_scheduler_settings.cache_clear()
    handle = AsyncMock(return_value=JobHealth())
    monkeypatch.setattr(AssessJobHealth, "handle", handle)
    check = SchedulerJobsCheck(
        MagicMock(), registry=MagicMock(), schedules=MagicMock(), evaluator=MagicMock()
    )
    try:
        await check.run()
    finally:
        get_scheduler_settings.cache_clear()
    query = handle.call_args.args[0]
    assert query.disabled == {HealthRule.STUCK, HealthRule.STALE}


def test_the_setting_accepts_exactly_the_rule_names() -> None:
    """A rule added to one list and not the other is caught here."""
    allowed = get_args(
        get_args(SchedulerSettings.model_fields["disabled_health_rules"].annotation)[0]
    )
    assert set(allowed) == {rule.value for rule in HealthRule}


_EVERY_RULE = JobHealth(
    overdue=("A",),
    stuck=("A",),
    failing=("A",),
    stale=("A",),
    backlogs=(
        LaneBacklog(
            lane=Lane.DEFAULT,
            waiting=("A",),
            oldest_wait=timedelta(hours=1),
            blocker=None,
            escalate=True,
        ),
    ),
    escalated=frozenset(HealthRule),
)


async def test_a_job_that_asked_to_fail_still_only_warns_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unless an operator allows it, no job can make the instance unready."""
    rows = await _check(monkeypatch, _EVERY_RULE).run()

    assert {row.status for row in rows.values()} == {CheckStatus.WARN, CheckStatus.PASS}
    assert CheckStatus.FAIL not in {row.status for row in rows.values()}


async def test_an_operator_can_let_jobs_fail_readiness(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the rows a job asked about fail; the others keep warning or passing."""
    monkeypatch.setenv("MENAGERIST_SCHEDULER_FAIL_ON_JOB_HEALTH", "true")
    get_scheduler_settings.cache_clear()
    try:
        everything = await _check(monkeypatch, _EVERY_RULE).run()
        only_stale = await _check(
            monkeypatch,
            JobHealth(
                stale=("A",), failing=("B",), escalated=frozenset({HealthRule.STALE})
            ),
        ).run()
    finally:
        get_scheduler_settings.cache_clear()

    assert {
        key: row.status for key, row in everything.items() if row.observed_value
    } == {key: CheckStatus.FAIL for key in everything if everything[key].observed_value}
    assert only_stale[STALE_KEY].status is CheckStatus.FAIL
    assert only_stale[FAILING_KEY].status is CheckStatus.WARN
    assert only_stale[OVERDUE_KEY].status is CheckStatus.PASS


async def _worried(_situation: JobSituation) -> str | None:
    return "Backups are switched off."


async def _fine(_situation: JobSituation) -> str | None:
    return None


async def _unplugged(_situation: JobSituation) -> str | None:
    raise OSError("no such device")


async def _buggy(_situation: JobSituation) -> str | None:
    raise RuntimeError("secret detail")


async def _hangs(_situation: JobSituation) -> str | None:
    await asyncio.Event().wait()
    return None


def _advised(*rules: HealthAdvice, title: str = "") -> AdvisedJob:
    return AdvisedJob(
        job=JobDefinition(job_key="tidy", title=title, advice=rules),
        situation=JobSituation(now=NOW, schedule=None, last_success=None),
    )


async def test_the_other_row_joins_every_sentence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The modules' warnings and the clock's share one row, which only ever warns."""
    monkeypatch.setenv("MENAGERIST_SCHEDULER_FAIL_ON_JOB_HEALTH", "true")
    get_scheduler_settings.cache_clear()
    health = JobHealth(advised=(_advised(_fine, _worried),), clock_ahead=timedelta(2))
    row = (await _check(monkeypatch, health).run())[OTHER_KEY]
    assert row.status is CheckStatus.WARN
    assert (row.observed_value, row.observed_unit) == (2, "warnings")
    assert row.output == (
        "Backups are switched off. The scheduler is 2 days ahead of this server's "
        + "clock. If a clock was wrong, scheduled jobs wait until the time catches up."
    )


async def test_a_rule_that_breaks_or_hangs_stops_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each becomes a sentence without the error, and only a bug logs a traceback."""
    monkeypatch.setattr(
        scheduler_jobs_check, "_ADVICE_TIMEOUT", timedelta(milliseconds=10)
    )
    health = JobHealth(
        advised=(
            _advised(_unplugged, title="Tidy up"),
            _advised(_buggy),
            _advised(_hangs, _worried),
        )
    )
    with capture_logs() as logs:
        row = (await _check(monkeypatch, health).run())[OTHER_KEY]
    assert row.output == (
        "A check for Tidy up could not run. A check for tidy could not run. "
        + "A check for tidy could not run. Backups are switched off."
    )
    assert [entry["log_level"] for entry in logs] == ["warning", "error", "warning"]


async def test_the_modules_rules_run_after_the_connection_is_released(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The readiness checks share one connection, so a slow rule must not hold it."""
    order: list[str] = []

    async def rule(_situation: JobSituation) -> str | None:
        order.append("rule")
        return None

    factory = MagicMock()
    factory.return_value.__aexit__ = AsyncMock(
        side_effect=lambda *_args: order.append("released")
    )
    monkeypatch.setattr(
        AssessJobHealth,
        "handle",
        AsyncMock(return_value=JobHealth(advised=(_advised(rule),))),
    )
    await SchedulerJobsCheck(
        factory, registry=MagicMock(), schedules=MagicMock(), evaluator=MagicMock()
    ).run()
    assert order == ["released", "rule"]


@pytest.mark.parametrize("advice", [True, False])
async def test_the_modules_rules_are_asked_for_only_in_the_detailed_report(
    monkeypatch: pytest.MonkeyPatch, advice: bool
) -> None:
    """The check passes its own setting on to the assessment."""
    handle = AsyncMock(return_value=JobHealth())
    monkeypatch.setattr(AssessJobHealth, "handle", handle)
    await SchedulerJobsCheck(
        MagicMock(),
        registry=MagicMock(),
        schedules=MagicMock(),
        evaluator=MagicMock(),
        advice=advice,
    ).run()
    assert handle.await_args is not None
    assert handle.await_args.args[0].advice is advice
