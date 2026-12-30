"""`status` and `metrics`: how the instance is doing, from the server's shell.

Both run the same use cases as the Status page and the metrics scrape, as the system
actor, so they report exactly what the app would.
"""

import os
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rich import box
from rich.console import Group
from rich.panel import Panel
from rich.text import Text

from app.platform import cli_rich
from app.platform.cli_output import Report
from app.platform.relative_time import format_relative_time
from app.platform.status_words import format_group, format_label, format_observed_value

if TYPE_CHECKING:
    from rich.console import Console

    from app.modules.system.application.get_version_detail import VersionDetail
    from app.modules.system.domain.readiness import ReadinessReport

# Exit codes, as monitoring plugins use them.
_EXIT = {"pass": 0, "warn": 1, "fail": 2}

_HEADLINES = {
    "pass": "Ready",
    "warn": "Ready, with warnings",
    "fail": "Not ready",
}


# --- status -------------------------------------------------------------------------


def _release(detail: VersionDetail) -> dict[str, Any] | None:
    release = detail.release
    if release is None:
        return None
    return {
        "status": release.status.value,
        "channel": release.channel.value,
        "latest": None if release.latest is None else release.latest.version,
        "checked_at": release.checked_at,
    }


def status_data(report: ReadinessReport, detail: VersionDetail) -> dict[str, Any]:
    """The report as plain data: what JSON shows and the renderers read."""
    checks = [
        {
            "key": key,
            "group": format_group(key.split(":", 1)[0]),
            "name": format_label(key.split(":", 1)[-1]),
            "status": observation.status.value,
            "value": observation.observed_value,
            "unit": observation.observed_unit,
            "shown": format_observed_value(
                observation.observed_value, observation.observed_unit
            ),
            "output": observation.output,
            "links": observation.links,
        }
        for key, observations in report.checks.items()
        for observation in observations
    ]
    info = detail.app_info
    return {
        "status": report.status.value,
        "version": info.version,
        "commit": info.short_sha,
        "release": _release(detail),
        "checks": checks,
    }


def _release_text(release: dict[str, Any] | None) -> Text | None:
    if release is None:
        return None
    match release["status"]:
        case "update_available":
            text = Text(f"Newer release: {release['latest']}", style="bold yellow")
        case "up_to_date":
            text = Text("Up to date", style="green")
        case "ahead":
            text = Text("Newer than every release", style="cyan")
        case "development":
            text = Text("Development build", style="cyan")
        case _:
            text = Text("No release information yet", style="dim")
    if release["checked_at"] is not None:
        text.append(f"  (checked {format_relative_time(release['checked_at'])})", "dim")
    return text


def _headline_panel(console: Console, data: dict[str, Any]) -> Panel:
    status = data["status"]
    version = Text.assemble(("Version  ", "dim"), (data["version"], "bold green"))
    if data["commit"]:
        version.append(f"  {data['commit']}", "dim")
    mark = f"{cli_rich.glyph(console, 'diamond')} "
    headline = Text.assemble(
        (mark, f"bold {cli_rich.colour_of(status)}"), (_HEADLINES[status], "bold")
    )
    lines: list[Text] = [version, headline]
    release = _release_text(data["release"])
    if release is not None:
        lines.append(release)
    return Panel(
        Group(*lines),
        title="menagerist status",
        title_align="left",
        border_style=cli_rich.colour_of(status),
        box=box.ROUNDED,
        padding=(0, 2),
    )


def _result(console: Console, check: dict[str, Any]) -> Group:
    lines: list[Text] = [Text(check["shown"])]
    if check["output"]:
        lines.append(Text(check["output"], style="dim"))
    arrow = cli_rich.glyph(console, "arrow")
    lines.extend(
        Text(f"{arrow} {url}", style="cyan") for url in check["links"].values()
    )
    return Group(*lines)


def _checks_table(console: Console, checks: list[dict[str, Any]]) -> Any:  # noqa: ANN401
    drawn = cli_rich.table("", "Check", "Result")
    by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for check in checks:
        by_group[check["group"]].append(check)
    for group, members in by_group.items():
        drawn.add_row(Text(), Text(group, style="bold cyan"), Text())
        for position, check in enumerate(members):
            drawn.add_row(
                cli_rich.severity_mark(console, check["status"]),
                Text(f"  {check['name']}"),
                _result(console, check),
                end_section=position == len(members) - 1,
            )
    return drawn


def _summary_panel(console: Console, data: dict[str, Any]) -> Panel:
    counts = Counter(check["status"] for check in data["checks"])
    summary = Text()
    for severity in ("pass", "warn", "fail"):
        if summary:
            summary.append("   ")
        summary.append_text(cli_rich.severity_mark(console, severity))
        summary.append(f" {counts[severity]} {severity}", cli_rich.colour_of(severity))
    return Panel.fit(
        summary,
        title=f"status: {data['status']}",
        border_style=cli_rich.colour_of(data["status"]),
        box=box.ROUNDED,
        padding=(0, 2),
    )


def render_status(console: Console, data: dict[str, Any]) -> None:
    """The headline, the checks grouped and marked, and a count of each result."""
    console.print(_headline_panel(console, data))
    console.print(_checks_table(console, data["checks"]))
    console.print(_summary_panel(console, data))


def plain_status(data: object) -> str:
    """One line per check, for logs and grep: status, check, value, message."""
    assert isinstance(data, dict)
    head = f"status: {data['status']}  version: {data['version']}"
    rows = [
        "  ".join(
            part
            for part in (
                check["status"].upper().ljust(4),
                check["key"],
                check["shown"],
                check["output"] or "",
            )
            if part
        )
        for check in data["checks"]
    ]
    return "\n".join([head, *rows])


async def _status() -> dict[str, Any]:
    from app.entrypoints.api.shared.access_guard import get_access_guard
    from app.modules.system.adapters.api.dependencies import (
        get_get_health_ready_detail_use_case,
        get_get_version_detail_use_case,
        get_readiness_session_factory,
        get_version_detail_sources,
    )
    from app.modules.system.application.get_health_ready_detail import (
        GetHealthReadyDetailQuery,
    )
    from app.modules.system.application.get_version_detail import GetVersionDetailQuery
    from app.platform.database import get_session_factory
    from app.shared_kernel.actor import SYSTEM_ACTOR

    guard = get_access_guard()
    report = await get_get_health_ready_detail_use_case(
        get_readiness_session_factory(), guard
    ).handle(GetHealthReadyDetailQuery(), SYSTEM_ACTOR)
    # Iterated to the end, so the dependency closes its session as FastAPI would.
    async for sources in get_version_detail_sources(get_session_factory()):
        detail = await get_get_version_detail_use_case(sources, guard).handle(
            GetVersionDetailQuery(), SYSTEM_ACTOR
        )
    return status_data(report, detail)


def status() -> Report:
    """Run the Status page's checks: exit 0 ready, 1 on a warning, 2 on a failure."""
    from app.platform.database import run_async

    data = run_async(_status())
    return Report(
        value=data,
        title="Status",
        exit_code=_EXIT[data["status"]],
        rich=render_status,
        plain=plain_status,
    )


# --- metrics ------------------------------------------------------------------------


def _samples(text: str) -> list[dict[str, Any]]:
    from prometheus_client.parser import text_string_to_metric_families

    return [
        {
            "family": family.name,
            "type": family.type,
            "help": family.documentation,
            "name": sample.name,
            "labels": dict(sample.labels),
            "value": sample.value,
        }
        for family in text_string_to_metric_families(text)
        for sample in family.samples
    ]


def _quantile(buckets: list[tuple[float, float]], q: float) -> float | None:
    """The `q` quantile from cumulative buckets, as Prometheus' `histogram_quantile`."""
    total = buckets[-1][1] if buckets else 0
    if not total:
        return None
    rank = q * total
    lower_bound, lower_count = 0.0, 0.0
    for bound, count in buckets:
        if count >= rank:
            if bound == float("inf"):
                return lower_bound
            width = count - lower_count
            share = (rank - lower_count) / width if width else 0
            return lower_bound + (bound - lower_bound) * share
        lower_bound, lower_count = bound, count
    return lower_bound  # pragma: no cover - the +Inf bucket always holds everything


def _seconds(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value * 1000:.0f} ms" if value < 1 else f"{value:.2f} s"


def _label_text(labels: dict[str, str]) -> str:
    return "  ".join(f"{key}={value}" for key, value in sorted(labels.items()))


def _histogram_rows(samples: list[dict[str, Any]]) -> list[tuple[str, ...]]:
    series: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"buckets": [], "count": 0.0, "sum": 0.0}
    )
    for sample in samples:
        labels = {k: v for k, v in sample["labels"].items() if k != "le"}
        entry = series[_label_text(labels)]
        if sample["name"].endswith("_bucket"):
            entry["buckets"].append((float(sample["labels"]["le"]), sample["value"]))
        elif sample["name"].endswith("_count"):
            entry["count"] = sample["value"]
        elif sample["name"].endswith("_sum"):
            entry["sum"] = sample["value"]
    rows: list[tuple[str, ...]] = []
    for series_name, entry in sorted(series.items()):
        buckets = sorted(entry["buckets"])
        count = entry["count"]
        rows.append(
            (
                series_name or "-",
                f"{count:.0f}",
                _seconds(entry["sum"] / count if count else None),
                _seconds(_quantile(buckets, 0.5)),
                _seconds(_quantile(buckets, 0.95)),
            )
        )
    return rows


def _number(value: float) -> str:
    return f"{value:.0f}" if float(value).is_integer() else f"{value:.3g}"


def render_metrics_summary(console: Console, data: object) -> None:
    """Each family as a table: counts per series, or times from the histograms."""
    assert isinstance(data, dict)
    samples: list[dict[str, Any]] = data["samples"]
    families: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sample in samples:
        families[sample["family"]].append(sample)
    console.print(
        cli_rich.result_panel(
            console,
            f"{len(families)} metric families, {len(samples)} samples",
            severity="info",
            title="menagerist metrics",
        )
    )
    for name, members in families.items():
        kind = members[0]["type"]
        console.print()
        console.print(
            Text.assemble((name, "bold"), ("  ", ""), (members[0]["help"], "dim"))
        )
        if kind == "histogram":
            drawn = cli_rich.table(
                "Series",
                "Count",
                "Mean",
                "Median",
                "95th",
                numbers=("Count", "Mean", "Median", "95th"),
            )
            for row in _histogram_rows(members):
                drawn.add_row(*row)
        else:
            drawn = cli_rich.table("Series", "Value", numbers=("Value",))
            for sample in members:
                drawn.add_row(
                    _label_text(sample["labels"]) or "-", _number(sample["value"])
                )
        console.print(drawn)


def _write_atomically(path: Path, text: str) -> None:
    """Write `text` to `path` through a temporary file, so no reader sees half of it."""
    handle, temporary = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        Path(temporary).replace(path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


async def _metrics_text() -> str:
    from app.entrypoints.api.shared.access_guard import get_access_guard
    from app.entrypoints.api.shared.http.prometheus_text import render_metrics
    from app.modules.system.adapters.api.dependencies import get_get_metrics_use_case
    from app.modules.system.application.get_metrics import GetMetricsQuery
    from app.platform.database import get_session_factory
    from app.shared_kernel.actor import SYSTEM_ACTOR

    async for use_case in get_get_metrics_use_case(
        get_session_factory(), get_access_guard()
    ):
        metrics = await use_case.handle(GetMetricsQuery(), SYSTEM_ACTOR)
    return render_metrics(metrics).decode("utf-8")


def metrics(*, output_file: Path | None = None) -> Report:
    """Show the metrics a Prometheus scrape would read.

    On a terminal they are summed up as tables; piped, or with `--format plain`, they
    are the Prometheus text itself.

    Args:
        output_file: Write the Prometheus text to this file instead, replacing it in
            one step (for node_exporter's textfile collector).
    """
    from app.modules.system.domain.metrics import MetricsDisabledError
    from app.platform.database import run_async

    try:
        text = run_async(_metrics_text())
    except MetricsDisabledError:
        return Report(
            value={
                "message": "Metrics are off. Set MENAGERIST_API_METRICS_ENABLED=true "
                + "and restart to turn them on."
            },
            exit_code=1,
            rich=lambda console, value: console.print(
                cli_rich.result_panel(console, value["message"], severity="warn")
            ),
        )
    if output_file is not None:
        _write_atomically(output_file, text)
        return Report(value={"message": f"Metrics written to {output_file}."})
    return Report(
        value={"samples": _samples(text)},
        rich=render_metrics_summary,
        plain=lambda _value: text.rstrip("\n"),
    )
