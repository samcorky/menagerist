"""`status` and `metrics`: exit codes, the three formats, and the textfile write."""

import io
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from rich.console import Console

from app.entrypoints.cli import system
from app.modules.system.application.get_version_detail import VersionDetail
from app.modules.system.domain.app_info import AppInfo
from app.modules.system.domain.metrics import MetricsDisabledError
from app.modules.system.domain.readiness import (
    CheckObservation,
    CheckStatus,
    ReadinessReport,
)
from app.platform.cli_output import OutputFormat, emit_result, set_format

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)

type SetStatus = Callable[[CheckStatus], None]

SCRAPE = """# HELP menagerist_info The installed version.
# TYPE menagerist_info gauge
menagerist_info{version="2027.01.0"} 1.0
# HELP menagerist_outbound_requests_total Requests made to other services.
# TYPE menagerist_outbound_requests_total counter
menagerist_outbound_requests_total{service="tmdb",status_class="2xx"} 412.0
# HELP menagerist_http_request_duration_seconds How long API requests took.
# TYPE menagerist_http_request_duration_seconds histogram
menagerist_http_request_duration_seconds_bucket{le="0.1",method="GET",route="/a"} 8.0
menagerist_http_request_duration_seconds_bucket{le="1.0",method="GET",route="/a"} 10.0
menagerist_http_request_duration_seconds_bucket{le="+Inf",method="GET",route="/a"} 10.0
menagerist_http_request_duration_seconds_count{method="GET",route="/a"} 10.0
menagerist_http_request_duration_seconds_sum{method="GET",route="/a"} 1.5
"""


def _observation(
    status: CheckStatus, value: float | str, unit: str, **extra: object
) -> CheckObservation:
    return CheckObservation(
        component_type="system",
        observed_value=value,
        observed_unit=unit,
        status=status,
        time=NOW,
        **extra,  # type: ignore[arg-type]
    )


def _report(status: CheckStatus) -> ReadinessReport:
    return ReadinessReport(
        status=status,
        checks={
            "database:responseTime": [_observation(CheckStatus.PASS, 4, "ms")],
            "storage:media": [
                _observation(
                    status,
                    "writable",
                    "state",
                    output="Media storage is nearly full.",
                    links={"about": "https://example.org/storage"},
                )
            ],
        },
    )


def _detail() -> VersionDetail:
    return VersionDetail(
        app_info=AppInfo(
            name="menagerist",
            version="2027.01.0",
            short_sha="261e885",
            migration_head=(),
        ),
        release=None,
    )


@pytest.fixture
def status_of(monkeypatch: pytest.MonkeyPatch) -> SetStatus:
    """Make `status` report the given overall result."""

    def set_status(status: CheckStatus) -> None:
        async def fake() -> dict[str, Any]:
            return system.status_data(_report(status), _detail())

        monkeypatch.setattr(system, "_status", fake)

    return set_status


@pytest.mark.parametrize(
    ("status", "code"),
    [(CheckStatus.PASS, 0), (CheckStatus.WARN, 1), (CheckStatus.FAIL, 2)],
)
def test_status_exits_as_monitoring_plugins_expect(
    status_of: SetStatus, status: CheckStatus, code: int
) -> None:
    """0 ready, 1 a warning, 2 a failure."""
    status_of(status)
    assert system.status().exit_code == code


def test_status_reads_each_check_as_the_status_page_does(status_of: SetStatus) -> None:
    """Group, name and value come from the shared status words."""
    status_of(CheckStatus.WARN)
    checks = system.status().value["checks"]  # type: ignore[index]
    assert checks[0] | {"links": {}} == {
        "key": "database:responseTime",
        "group": "Database",
        "name": "Response Time",
        "status": "pass",
        "value": 4,
        "unit": "ms",
        "shown": "4 ms",
        "output": None,
        "links": {},
    }
    assert checks[1]["shown"] == "Writable"


def test_status_plain_is_one_line_per_check(
    status_of: SetStatus, capsys: pytest.CaptureFixture[str]
) -> None:
    """Grep-friendly lines; JSON has the same report."""
    status_of(CheckStatus.WARN)
    set_format(OutputFormat.PLAIN)
    emit_result(system.status())
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "status: warn  version: 2027.01.0"
    assert lines[1] == "PASS  database:responseTime  4 ms"
    assert lines[2].startswith("WARN  storage:media  Writable  Media storage")

    set_format(OutputFormat.JSON)
    emit_result(system.status())
    assert json.loads(capsys.readouterr().out)["status"] == "warn"


def _rendered(data: object, renderer: Callable[[Console, Any], None]) -> str:
    stream = io.StringIO()
    renderer(Console(file=stream, width=100, highlight=False), data)
    return stream.getvalue()


def test_status_on_a_terminal_marks_and_counts_the_checks(status_of: SetStatus) -> None:
    """The headline, the grouped checks, the link and the count of each result."""
    status_of(CheckStatus.FAIL)
    data = system.status().value
    out = _rendered(data, system.render_status)
    assert "menagerist status" in out
    assert "Not ready" in out
    assert "2027.01.0" in out
    assert "Database" in out
    assert "✓" in out
    assert "✗" in out
    assert "→ https://example.org/storage" in out
    assert "1 pass" in out
    assert "1 fail" in out


def test_status_shows_the_stored_release_check() -> None:
    """A newer release is named, with when it was looked for."""
    release = {
        "status": "update_available",
        "channel": "stable",
        "latest": "2027.01.1",
        "checked_at": (datetime.now(UTC) - timedelta(hours=3)).isoformat(),
    }
    text = system._release_text(release)
    assert text is not None
    assert text.plain == "Newer release: 2027.01.1  (checked about 3 hours ago)"
    assert system._release_text(None) is None
    for state, words in (
        ("up_to_date", "Up to date"),
        ("ahead", "Newer than every release"),
        ("development", "Development build"),
        ("no_release", "No release information yet"),
    ):
        shown = system._release_text(release | {"status": state, "checked_at": None})
        assert shown is not None
        assert shown.plain == words


def test_metrics_on_a_terminal_sum_up_each_family(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Counts per series, and a histogram's mean, median and 95th percentile."""

    async def fake() -> str:
        return SCRAPE

    monkeypatch.setattr(system, "_metrics_text", fake)
    report = system.metrics()
    out = _rendered(report.value, system.render_metrics_summary)
    assert "3 metric families" in out
    assert "service=tmdb  status_class=2xx" in out
    assert "412" in out
    assert "method=GET  route=/a" in out
    assert "150 ms" in out  # the mean: 1.5 s over 10 requests
    assert "62 ms" in out  # the median, 62.5 ms, from the buckets


def test_metrics_piped_are_the_prometheus_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Plain output is exactly the scrape; JSON is the samples."""

    async def fake() -> str:
        return SCRAPE

    monkeypatch.setattr(system, "_metrics_text", fake)
    set_format(OutputFormat.PLAIN)
    emit_result(system.metrics())
    assert capsys.readouterr().out == SCRAPE

    set_format(OutputFormat.JSON)
    emit_result(system.metrics())
    samples = json.loads(capsys.readouterr().out)["samples"]
    assert samples[0] == {
        "family": "menagerist_info",
        "type": "gauge",
        "help": "The installed version.",
        "name": "menagerist_info",
        "labels": {"version": "2027.01.0"},
        "value": 1.0,
    }


def test_metrics_write_a_file_in_one_step(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The file is replaced whole, and no temporary file is left behind."""

    async def fake() -> str:
        return SCRAPE

    monkeypatch.setattr(system, "_metrics_text", fake)
    target = tmp_path / "menagerist.prom"
    target.write_text("old", encoding="utf-8")

    report = system.metrics(output_file=target)

    assert target.read_text(encoding="utf-8") == SCRAPE
    assert str(target) in str(report.value["message"])  # type: ignore[index]
    assert [path.name for path in tmp_path.iterdir()] == ["menagerist.prom"]


def test_a_failed_write_leaves_no_temporary_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """If the swap fails, the half-written file is removed."""

    def fail(_self: Path, _target: Path) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        system._write_atomically(tmp_path / "m.prom", SCRAPE)
    assert list(tmp_path.iterdir()) == []


def test_metrics_that_are_off_say_how_to_turn_them_on(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A yellow panel on a terminal, and exit code 1."""

    async def off() -> str:
        raise MetricsDisabledError

    monkeypatch.setattr(system, "_metrics_text", off)
    report = system.metrics()
    assert report.exit_code == 1
    assert report.rich is not None
    out = _rendered(report.value, report.rich)
    assert "MENAGERIST_API_METRICS_ENABLED=true" in out


def test_quantiles_follow_histogram_quantile() -> None:
    """Interpolated inside the bucket; an empty histogram has none."""
    buckets = [(0.1, 8.0), (1.0, 10.0), (float("inf"), 10.0)]
    assert system._quantile(buckets, 0.5) == pytest.approx(0.0625)
    assert system._quantile(buckets, 0.95) == pytest.approx(0.775)
    assert system._quantile([(1.0, 0.0), (float("inf"), 0.0)], 0.5) is None
    assert system._quantile([(1.0, 2.0), (float("inf"), 4.0)], 0.9) == 1.0
    assert system._seconds(None) == "-"
    assert system._seconds(2.5) == "2.50 s"
