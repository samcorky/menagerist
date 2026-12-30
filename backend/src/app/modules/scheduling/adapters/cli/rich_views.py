"""How the `job` commands' results look on a terminal."""

from datetime import datetime
from typing import TYPE_CHECKING, Any

from rich.text import Text

from app.platform import cli_rich

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from rich.console import Console

_LANE_COLOURS = {"default": "cyan", "heavy": "yellow"}

_RUN_SEVERITY = {
    "succeeded": "ok",
    "skipped": "info",
    "queued": "info",
    "running": "info",
    "failed": "fail",
    "abandoned": "fail",
}


def _when(value: object) -> Text:
    """A next run as a local date and time, as the Scheduled tasks page shows it."""
    if value is None:
        return Text("Not scheduled", style="dim italic")
    moment = (
        value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    )
    return Text(moment.astimezone().strftime("%Y-%m-%d %H:%M"))


def render_jobs(console: Console, rows: Sequence[Mapping[str, Any]]) -> None:
    """Each job with its lane, schedule, next run and whether it is running now."""
    if not rows:
        console.print(Text("No jobs are registered.", style="dim italic"))
        return
    drawn = cli_rich.table("Job", "Lane", "Schedule", "Next run", "Now", title="Jobs")
    for row in rows:
        lane = str(row["lane"])
        running = row["active_run_id"] is not None
        drawn.add_row(
            Text(str(row["job_key"]), style="bold"),
            cli_rich.tag(lane, _LANE_COLOURS.get(lane, "white")),
            Text(
                str(row["schedule"] or "-"), style="dim" if not row["schedule"] else ""
            ),
            _when(row["next_run_at"]),
            Text.assemble(
                (f"{cli_rich.glyph(console, 'dot')} ", "bold cyan"), ("running", "cyan")
            )
            if running
            else Text(""),
        )
    console.print(drawn)


def render_run(console: Console, result: Mapping[str, Any]) -> None:
    """How a run ended, marked by its outcome, with any error."""
    status = str(result["status"])
    facts: dict[str, Any] = {
        "Job": Text(str(result["job_key"]), style="bold"),
        "Run": Text(str(result["run_id"]), style="dim"),
    }
    if result.get("error"):
        facts["Error"] = Text(str(result["error"]), style="red")
    console.print(
        cli_rich.result_panel(
            console,
            f"Run {status}",
            severity=_RUN_SEVERITY.get(status, "info"),
            body=cli_rich.facts(facts),
            title="job run",
        )
    )
